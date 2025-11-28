# File: src/app.py

import os
import json
import uuid  # <-- NEW: Imported to validate UUIDs
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from pydantic_settings import BaseSettings
from typing import List, Dict, Optional
import logging
from dotenv import load_dotenv
import uvicorn
import asyncpg

# Load environment variables
load_dotenv()

# Configure Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - [%(levelname)s] - %(message)s",
)
logger = logging.getLogger(__name__)

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from openai import AsyncOpenAI
import motor.motor_asyncio

from models import AfterClassAskRequest

# --- 1. Configuration and Initialization ---
class Settings(BaseSettings):
    OPENAI_API_KEY: str
    MONGO_URI: str
    POSTGRES_URL: str
    PORT: int = 0000

    def get_clean_postgres_url(self) -> str:
        if "?" in self.POSTGRES_URL:
            return self.POSTGRES_URL.split("?")[0]
        return self.POSTGRES_URL

settings = Settings()

pg_pool = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global pg_pool
    try:
        clean_url = settings.get_clean_postgres_url()
        logger.info(f"Connecting to PostgreSQL...")
        pg_pool = await asyncpg.create_pool(dsn=clean_url)
        logger.info("Connected to PostgreSQL successfully.")
    except Exception as e:
        logger.error(f"Failed to connect to PostgreSQL: {e}")
        raise e
    yield
    if pg_pool:
        await pg_pool.close()
        logger.info("Closed PostgreSQL connection.")

app = FastAPI(title="Unified Conversation Service", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

openai_client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
mongo_client = motor.motor_asyncio.AsyncIOMotorClient(settings.MONGO_URI)
db = mongo_client["your_db_name"]
sessions_collection = db["your_collection_name"]

LIVE_QUESTION_LIMIT = 3

# --- 2. Database Helper Functions (PostgreSQL) ---

def is_valid_uuid(val: str) -> bool:
    """Checks if a string is a valid UUID."""
    try:
        uuid.UUID(str(val))
        return True
    except ValueError:
        return False

async def get_student_name_from_pg(student_id: str) -> str:
    """
    Queries sos.student for name.
    SAFEGUARD: Checks if student_id is a valid UUID first.
    """
    # --- FIX: Validate UUID before querying ---
    if not student_id or not is_valid_uuid(student_id):
        logger.warning(f"Invalid UUID format received: '{student_id}'. Skipping PG fetch.")
        return "Student" # Return generic name if ID is invalid

    if not pg_pool: return "Unknown Student"
    
    try:
        async with pg_pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT firstname, lastname FROM sos.student WHERE studentid = $1", 
                student_id
            )
            if row:
                return f"{row['firstname']} {row['lastname']}"
    except Exception as e:
        logger.error(f"Error fetching student name for ID {student_id}: {e}")
    
    return "Student"

async def get_lesson_context_from_pg(process_id: str) -> Dict:
    default_context = {"subject": "General", "topic": "General", "chapter": "General"}
    
    if not process_id: return default_context
    if not pg_pool: return default_context

    try:
        async with pg_pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT subject_name, sub_topic, chapter_title 
                FROM sos.lesson_plans 
                WHERE process_selector_id = $1
                """, 
                process_id
            )
            if row:
                return {
                    "subject": row['subject_name'],
                    "topic": row['sub_topic'],
                    "chapter": row['chapter_title']
                }
    except Exception as e:
        logger.error(f"Error fetching lesson plan for ProcessID {process_id}: {e}")
    
    return default_context

# --- 3. Logic Helpers ---

async def get_session(sessionId: str, classId: str, sectionId: str):
    session_doc = await sessions_collection.find_one({"sessionId": sessionId})
    if not session_doc:
        new_session = {
            "sessionId": sessionId, "classId": classId, "sectionId": sectionId,
            "startTime": datetime.now(timezone.utc),
            "liveInteractions": [], "pendingStudents": [], "afterClassConversations": {},
            "studentActivities": []
        }
        await sessions_collection.insert_one(new_session)
        return new_session
    return session_doc

async def classify_student_intent(text: str) -> Dict:
    prompt = f"""Analyze statement: "{text}".
Classify intent into: "ask_question", "request_restroom", "report_return", "end_conversation", "emergency".
Response JSON: {{"intent": "...", "detail": "..."}}"""
    try:
        response = await openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"}
        )
        return json.loads(response.choices[0].message.content)
    except:
        return {"intent": "ask_question", "detail": text}

async def get_ai_answer_with_context(context: Dict, question: str, history_list: List[dict]) -> Dict:
    history_text = "\n".join([f"Q: {i['question']}\nA: {i['answer']}" for i in history_list])
    
    system_instruction = f"""You are an expert AI Tutor.
Current Context:
- Subject: {context.get('subject')}
- Chapter: {context.get('chapter')}
- Specific Topic: {context.get('topic')}

Your Goal: Answer the student's doubt clearly and concisely based on the Topic.
CRITICAL LANGUAGE RULE: You MUST reply in the EXACT SAME LANGUAGE as the "Student Question". 
If the student asks in Malayalam, you answer in Malayalam. If Tamil, answer in Tamil.

Format: Return a JSON object with keys "language" (e.g., 'Malayalam', 'English') and "answer".
"""
    user_prompt = f"""History: {history_text}
Student Question: "{question}"
"""
    try:
        response = await openai_client.chat.completions.create(
            model="gpt-4o-mini", 
            messages=[{"role": "system", "content": system_instruction}, {"role": "user", "content": user_prompt}], 
            response_format={"type": "json_object"}
        )
        return json.loads(response.choices[0].message.content)
    except Exception as e:
        logger.error(f"AI Error: {e}")
        return {"language": "unknown", "answer": "I apologize, I couldn't process that."}

# --- 4. WebSocket Endpoint ---
@app.websocket("/ws/{sessionId}/{classId}/{sectionId}")
async def websocket_endpoint(websocket: WebSocket, sessionId: str, classId: str, sectionId: str):
    await websocket.accept()
    logger.info(f"WebSocket connected: {sessionId}")
    await websocket.send_json({"action": "CONNECTION_SUCCESSFUL", "payload": {"message": "Connected"}})
    
    try:
        while True:
            data = await websocket.receive_json()
            event = data.get("event")
            payload = data.get("payload", {})
            
            studentId = payload.get("studentId")
            processId = payload.get("processId")
            
            if not all([event, studentId, processId]):
                continue

            studentName = await get_student_name_from_pg(studentId)
            lesson_context = await get_lesson_context_from_pg(processId)
            
            # Only log if names/context found to keep logs clean
            if studentName != "Student":
                logger.info(f"Event from {studentName} regarding {lesson_context['topic']}")

            session = await get_session(sessionId, classId, sectionId)

            if event == "hand_raise":
                response = {
                    "action": "PROMPT_FOR_CLARIFICATION",
                    "payload": {"message_to_speak": f"Yes {studentName}, how can I help you?"}
                }
                await websocket.send_json(response)

            elif event == "student_response":
                text = payload.get("text")
                if not text: continue

                intent_data = await classify_student_intent(text)
                intent = intent_data.get("intent")

                if intent == "ask_question":
                    live_interactions = session.get("liveInteractions", [])
                    if len(live_interactions) < LIVE_QUESTION_LIMIT:
                        
                        question = text # Use raw text to preserve language

                        ai_response = await get_ai_answer_with_context(lesson_context, question, live_interactions)
                        
                        new_interaction = { 
                            "studentId": studentId,
                            "studentName": studentName,
                            "processId": processId,
                            "question": question,
                            "answer": ai_response.get("answer"), 
                            "language": ai_response.get("language"), 
                            "timestamp": datetime.now(timezone.utc),
                            "context": lesson_context
                        }
                        await sessions_collection.update_one({"sessionId": sessionId}, {"$push": {"liveInteractions": new_interaction}})
                        response = {"action": "DELIVER_ANSWER", "payload": {"answer_to_speak": ai_response.get("answer")}}
                    else:
                        pending_student_data = {"studentId": studentId, "studentName": studentName, "timestamp": datetime.now(timezone.utc), "status": "waiting"}
                        await sessions_collection.update_one({"sessionId": sessionId}, {"$addToSet": {"pendingStudents": pending_student_data}})
                        response = {"action": "QUEUE_AND_INFORM", "payload": {"message_to_speak": f"That's a great question, {studentName}. I'll get back to you right after class."}}
                    await websocket.send_json(response)

                elif intent == "request_restroom":
                    activity_log = { "studentId": studentId, "studentName": studentName, "activity": "restroom", "outTime": datetime.now(timezone.utc), "inTime": None }
                    await sessions_collection.update_one({"sessionId": sessionId}, {"$push": {"studentActivities": activity_log}})
                    response = {"action": "ACKNOWLEDGE", "payload": {"message_to_speak": f"Of course, {studentName}. Be back soon."}}
                    await websocket.send_json(response)

                elif intent == "report_return":
                    await sessions_collection.update_one(
                        {"sessionId": sessionId, "studentActivities": {"$elemMatch": {"studentId": studentId, "inTime": None}}},
                        {"$set": {"studentActivities.$.inTime": datetime.now(timezone.utc)}}
                    )
                    response = {"action": "ACKNOWLEDGE", "payload": {"message_to_speak": f"Welcome back, {studentName}."}}
                    await websocket.send_json(response)

                elif intent == "end_conversation":
                    response = {"action": "ACKNOWLEDGE", "payload": {"message_to_speak": "You're welcome!"}}
                    await websocket.send_json(response)
                
                elif intent == "emergency":
                    response = {"action": "ACKNOWLEDGE", "payload": {"message_to_speak": "Please alert your teacher immediately."}}
                    await websocket.send_json(response)

    except WebSocketDisconnect:
        logger.info(f"Disconnected: {sessionId}")
    except Exception as e:
        logger.error(f"WS Error: {e}", exc_info=True)

# --- 5. After-Class Endpoints ---

@app.get("/pending/next")
async def get_next_pending_student(sessionId: str):
    session = await sessions_collection.find_one({"sessionId": sessionId})
    if not session: raise HTTPException(status_code=404, detail="Session not found.")
    for student in session.get("pendingStudents", []):
        if student.get("status") == "waiting":
            return {
                "studentId": student["studentId"],
                "studentName": student["studentName"], 
                "message_to_speak": f"Hi {student['studentName']}, thanks for your patience. Now, what was your doubt?"
            }
    return {"studentId": None, "studentName": None, "message_to_speak": "Looks like we've answered everyone's questions!"}

@app.post("/ask-afterclass")
async def handle_ask_afterclass(request: AfterClassAskRequest):
    logger.info(f"Handling POST /ask-afterclass for student ID '{request.studentId}'")
    
    studentName = await get_student_name_from_pg(request.studentId)
    lesson_context = await get_lesson_context_from_pg(request.processId)
    
    ai_response = await get_ai_answer_with_context(lesson_context, request.question, [])
    
    if ai_response.get("language") == "unknown":
        raise HTTPException(status_code=500, detail="AI Error")

    new_interaction = {
        "studentId": request.studentId,
        "studentName": studentName,
        "processId": request.processId,
        "question": request.question,
        "answer": ai_response.get("answer"),
        "language": ai_response.get("language"),
        "timestamp": datetime.now(timezone.utc),
        "context": lesson_context
    }

    await sessions_collection.update_one(
        {"sessionId": request.sessionId},
        {"$push": {f"afterClassConversations.{request.studentId}": new_interaction}}
    )
    await sessions_collection.update_one(
        {"sessionId": request.sessionId, "pendingStudents.studentId": request.studentId},
        {"$set": {"pendingStudents.$.status": "resolved"}}
    )
    return {"action": "DELIVER_ANSWER", "answer_to_speak": ai_response.get("answer")}

if __name__ == "__main__":
    logger.info(f"Starting server on http://0.0.0.0:{settings.PORT}")
    uvicorn.run(app, host="0.0.0.0", port=settings.PORT, reload=True)