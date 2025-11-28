# Use full Python 3.12 base image for compatibility with binary packages like cv2, insightface
FROM python:3.12

# Set working directory inside the container
WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    libpoppler-cpp-dev \
    poppler-utils \
    build-essential \
    libgl1 \
    git \
    cmake \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Copy the requirements.txt to leverage Docker layer caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy the full application code into the container
COPY . .

# Expose the port used by FastAPI
EXPOSE 2010

# Environment variable for production
ENV ENVIRONMENT=production

# Command to run FastAPI app using uvicorn
# Adjust `src.app:app` to your actual FastAPI instance path (e.g., main:app)
CMD ["uvicorn", "src.app:app", "--host", "0.0.0.0", "--port", "2010"]
