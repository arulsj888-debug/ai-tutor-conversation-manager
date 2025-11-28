# AI Tutor & Real-Time Conversation Manager

A unified backend service that acts as an intelligent teaching assistant inside the classroom. It manages real-time voice interactions between students and an AI tutor, determining intent (e.g., questions vs. requests) and generating context-aware responses.

## 🚀 Features

*   **Intent Classification:** Uses OpenAI GPT-4 to classify student speech into categories like `ask_question`, `request_restroom`, or `emergency`.
*   **Context-Aware Q&A:** Fetches lesson plans from PostgreSQL to provide accurate, curriculum-aligned answers.
*   **Language Adaptation:** Detects the student's language (e.g., Malayalam, Tamil) and responds in the same language.
*   **Intelligent Queuing:** Handles high traffic by queuing questions for after-class resolution if the live limit is reached.
*   **Hybrid Database Architecture:** Uses MongoDB for conversation logs/state and PostgreSQL for structured school data.

## 🛠️ Tech Stack

*   **Framework:** FastAPI (Python 3.12.4)
*   **AI:** OpenAI API (GPT-4o Mini)
*   **Databases:** MongoDB (Motor Async), PostgreSQL (AsyncPG)
*   **Real-time:** WebSockets

## 📋 Prerequisites

*   **Python 3.12.4**
*   **MongoDB** & **PostgreSQL**
*   **OpenAI API Key**

## ⚙️ Installation

1.  **Clone the repository:**
    ```bash
    git clone https://github.com/YOUR_USERNAME/ai-tutor-conversation-manager.git
    cd ai-tutor-conversation-manager
    ```

2.  **Create a virtual environment:**
    ```bash
    python -m venv venv
    source venv/bin/activate  # Linux/Mac
    # venv\Scripts\activate  # Windows
    ```

3.  **Install dependencies:**
    ```bash
    pip install -r requirements.txt
    ```

4.  **Configuration:**
    *   Create a `.env` file in `src/`:
        ```env
        OPENAI_API_KEY=your_key
        MONGO_URI=your_mongo_uri
        POSTGRES_URL=your_postgres_url
        ```

## 🚀 Usage

1.  **Start the Server:**
    ```bash
    python src/app.py
    ```
    *Server runs on port 0000.*

2.  **WebSocket Connection:**
    *   Connect to `/ws/{sessionId}/{classId}/{sectionId}`.
    *   Send JSON events like `student_response` or `hand_raise`.

3.  **After-Class API:**
    *   Use `/ask-afterclass` endpoint to resolve queued questions.

---
**Note:** This system is designed to work alongside a frontend voice interface.