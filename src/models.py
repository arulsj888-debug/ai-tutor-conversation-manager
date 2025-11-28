# File: src/models.py

from pydantic import BaseModel, Field

class AfterClassAskRequest(BaseModel):
    """
    Defines the structure for the HTTP POST request to /ask-afterclass.
    Refactored to rely on IDs. Name and Subject are fetched from DB.
    """
    sessionId: str = Field(..., description="The unique string for the teaching session")
    studentId: str = Field(..., description="The unique ID for the student")
    processId: str = Field(..., description="The process selector ID to fetch lesson context")
    question: str = Field(..., description="The student's question")