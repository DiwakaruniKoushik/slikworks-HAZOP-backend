# HAZOP Backend System

A comprehensive FastAPI-based backend system for HAZOP (Hazard and Operability Study) analysis with AI-powered semantic matching and multiple data input methods.

---

## 🎯 Overview

This backend provides a complete solution for managing HAZOP studies, including:
- **Architecture Management** - Upload and display process diagrams
- **Data Management** - Functions, Guidewords, and Hazards
- **AI-Powered Matching** - Intelligent hazard identification using semantic embeddings
- **User Control** - Manual override system for custom mappings
- **Multiple Input Methods** - Manual entry, Excel upload, and OCR image processing

---

## 🏗️ Architecture
```
HAZOP Backend (Port 5003)
├── FastAPI REST API
├── MongoDB Database
├── Sentence Transformers (Local AI)
├── Tesseract OCR (Image Processing)
└── Optional: Claude LLM (Fallback)
```

**Technology Stack:**
- **Framework:** FastAPI 0.104.1
- **Database:** MongoDB (Motor async driver)
- **AI/ML:** Sentence Transformers, PyTorch, scikit-learn
- **OCR:** Tesseract, OpenCV, Pillow
- **Data Processing:** Pandas, openpyxl
- **Python:** 3.12

---

## 📋 Table of Contents

- [Features](#-features)
- [Prerequisites](#-prerequisites)
- [Installation](#-installation)
- [Configuration](#-configuration)
- [Running the Server](#-running-the-server)
- [API Documentation](#-api-documentation)
- [Usage Examples](#-usage-examples)
- [Project Structure](#-project-structure)
- [API Endpoints](#-api-endpoints)
- [Data Formats](#-data-formats)
- [Semantic Matching](#-semantic-matching)
- [Manual Overrides](#-manual-overrides)
- [Troubleshooting](#-troubleshooting)
- [Contributing](#-contributing)

---

## ✨ Features

### Core Features
- ✅ **Architecture Management** - Upload process diagrams (images/PDFs) with show/hide controls
- ✅ **Functions Management** - Define process functions with custom IDs
- ✅ **Guidewords Management** - HAZOP guidewords (No, More, Less, Reverse, etc.)
- ✅ **Hazards Management** - Safety hazards database
- ✅ **Multi-Study Support** - Manage multiple HAZOP studies independently

### Data Input Methods (3 Ways for Each Data Type)
- ✅ **Manual Entry** - Direct JSON/API input
- ✅ **Excel Upload** - Parse `.xlsx`/`.xls` files
- ✅ **Image OCR** - Extract data from images using Tesseract

### AI-Powered Features
- ✅ **Semantic Matching** - AI matches hazards to Function+Guideword pairs
- ✅ **Vector Embeddings** - 384-dimensional semantic understanding
- ✅ **Cosine Similarity** - Ranks hazards by relevance (0-1 score)
- ✅ **Adaptive Thresholds** - Dynamic filtering based on match quality
- ✅ **LLM Fallback** (Optional) - Claude AI for edge cases
- ✅ **Embedding Cache** - Performance optimization

### User Control
- ✅ **Manual Override System** - Users can reject AI and define custom mappings
- ✅ **Priority System** - Manual > AI > LLM
- ✅ **Audit Trail** - Track who, when, and why changes were made
- ✅ **Notes/Reasoning** - Document decision-making

### Quality & Performance
- ✅ **Validation** - Comprehensive input validation and error handling
- ✅ **Duplicate Prevention** - Custom ID uniqueness enforcement
- ✅ **Async Operations** - Non-blocking database and AI operations
- ✅ **Bulk Operations** - Process multiple items efficiently
- ✅ **Auto-Generated Docs** - Swagger UI and ReDoc

---

## 📦 Prerequisites

### Required
- **Python 3.12**
- **MongoDB** (local or cloud instance)
- **Tesseract OCR** (for image processing)

### Optional
- **Anthropic API Key** (for LLM fallback feature)

---

## 🚀 Installation

### Step 1: Clone Repository
```bash
git clone <repository-url>
cd slikworks-HAZOP-backend
```

### Step 2: Create Virtual Environment
```bash
# Create virtual environment with Python 3.12
py -3.12 -m venv venv

# Activate virtual environment
# Windows:
venv\Scripts\activate

# macOS/Linux:
source venv/bin/activate
```

### Step 3: Install Python Dependencies
```bash
pip install -r requirements.txt
```

### Step 4: Install Tesseract OCR

**Windows:**
1. Download from: https://github.com/UB-Mannheim/tesseract/wiki
2. Run installer (install to `C:\Program Files\Tesseract-OCR`)
3. Add to PATH or configure in `.env`

**macOS:**
```bash
brew install tesseract
```

**Linux:**
```bash
sudo apt-get install tesseract-ocr
```

**Verify Installation:**
```bash
tesseract --version
```

### Step 5: Install and Start MongoDB

**Windows:**
```bash
# Start MongoDB service
net start MongoDB
```

**macOS:**
```bash
brew services start mongodb-community
```

**Linux:**
```bash
sudo systemctl start mongod
```

---

## ⚙️ Configuration

### Create `.env` File

Copy `.env.example` to `.env` and configure:
```env
# Database Configuration
MONGODB_URL=mongodb://localhost:27017
DATABASE_NAME=hazop_db

# Collaboration Service
COLLABORATION_SERVICE_URL=http://127.0.0.1:5001
COLLABORATION_WEBHOOK_SECRET=your_hazop_webhook_secret_here

# Service Configuration
SERVICE_PORT=5003

# CORS - Add your frontend URLs
ALLOWED_ORIGINS=["http://localhost:3000","http://127.0.0.1:3000"]

# OCR Configuration (Leave empty if tesseract is in PATH)
TESSERACT_CMD=

# LLM Configuration (Optional - for semantic matching fallback)
ANTHROPIC_API_KEY=
LLM_MODEL=claude-sonnet-4-20250514
```

### Configuration Options

| Variable | Description | Required | Default |
|----------|-------------|----------|---------|
| `MONGODB_URL` | MongoDB connection string | Yes | `mongodb://localhost:27017` |
| `DATABASE_NAME` | Database name | Yes | `hazop_db` |
| `SERVICE_PORT` | Server port | No | `5003` |
| `TESSERACT_CMD` | Path to Tesseract (if not in PATH) | No | Auto-detect |
| `ANTHROPIC_API_KEY` | Claude API key for LLM fallback | No | Disabled |
| `ALLOWED_ORIGINS` | CORS allowed origins | No | `localhost:3000` |

---

## 🏃 Running the Server

### Development Mode (with auto-reload)
```bash
uvicorn app.main:app --reload --port 5003
```

### Production Mode
```bash
uvicorn app.main:app --host 0.0.0.0 --port 5003 --workers 4
```

### Verify Server is Running
```bash
curl http://127.0.0.1:5003/health
```

**Expected Response:**
```json
{"status": "healthy", "service": "hazop"}
```

---

## 📚 API Documentation

### Interactive Documentation

Once the server is running, access:

- **Swagger UI:** http://127.0.0.1:5003/docs
- **ReDoc:** http://127.0.0.1:5003/redoc

### Postman Collection

Import the OpenAPI schema from `/docs` for use with Postman or other API clients.

---

## 💡 Usage Examples

### Example 1: Upload Functions via Excel

**Prepare Excel file (`functions.xlsx`):**

| Function ID | Function Name        |
|-------------|----------------------|
| F001        | Control Temperature  |
| F002        | Monitor Pressure     |
| F003        | Regulate Flow        |

**API Call:**
```bash
curl -X POST "http://127.0.0.1:5003/api/v1/hazop-data/functions/excel" \
  -F "hazop_study_id=study-001" \
  -F "uploaded_by=user@example.com" \
  -F "file=@functions.xlsx"
```

**Response:**
```json
{
  "success": true,
  "data_type": "functions",
  "count": 3,
  "message": "Successfully created 3 functions"
}
```

---

### Example 2: Semantic Matching - Find Hazards

**API Call:**
```bash
curl "http://127.0.0.1:5003/api/v1/semantic-matching/match-hazards-with-override?hazop_study_id=study-001&function_id=F001&guideword_id=GW002"
```

**Response:**
```json
{
  "hazop_study_id": "study-001",
  "function_id": "F001",
  "guideword_id": "GW002",
  "success": true,
  "method": "semantic_matching",
  "total_matches": 3,
  "matches": [
    {
      "hazard_id": "H001",
      "hazard_name": "Overheating",
      "similarity_score": 0.85,
      "source": "semantic"
    },
    {
      "hazard_id": "H003",
      "hazard_name": "Fire",
      "similarity_score": 0.78,
      "source": "semantic"
    },
    {
      "hazard_id": "H007",
      "hazard_name": "Thermal Runaway",
      "similarity_score": 0.65,
      "source": "semantic"
    }
  ]
}
```

---

### Example 3: Create Manual Override

**API Call:**
```bash
curl -X POST "http://127.0.0.1:5003/api/v1/hazard-mapping/override" \
  -H "Content-Type: application/json" \
  -d '{
    "hazop_study_id": "study-001",
    "function_id": "F001",
    "guideword_id": "GW002",
    "hazard_ids": ["H001"],
    "override_type": "manual",
    "notes": "Only Overheating is relevant, Fire is too extreme",
    "created_by": "safety_engineer@example.com"
  }'
```

**Response:**
```json
{
  "id": "507f1f77bcf86cd799439011",
  "hazop_study_id": "study-001",
  "function_id": "F001",
  "guideword_id": "GW002",
  "hazard_ids": ["H001"],
  "override_type": "manual",
  "notes": "Only Overheating is relevant, Fire is too extreme",
  "created_by": "safety_engineer@example.com",
  "created_at": "2025-01-20T10:30:00Z"
}
```

---

### Example 4: Upload Architecture Image

**API Call:**
```bash
curl -X POST "http://127.0.0.1:5003/api/v1/architecture/upload" \
  -F "hazop_study_id=study-001" \
  -F "uploaded_by=user@example.com" \
  -F "file=@process_diagram.png"
```

**Response:**
```json
{
  "id": "507f1f77bcf86cd799439012",
  "hazop_study_id": "study-001",
  "filename": "process_diagram.png",
  "file_type": "image/png",
  "file_size": 524288,
  "is_visible": false,
  "uploaded_by": "user@example.com",
  "uploaded_at": "2025-01-20T10:35:00Z"
}
```

---

## 📁 Project Structure
```
slikworks-HAZOP-backend/
├── app/
│   ├── api/
│   │   └── v1/
│   │       ├── __init__.py
│   │       ├── hazop.py                    # Basic HAZOP endpoints
│   │       ├── architecture.py             # Architecture management
│   │       ├── hazop_data.py               # Functions, Guidewords, Hazards
│   │       ├── semantic_matching.py        # AI matching endpoints
│   │       └── hazard_mapping.py           # Override system
│   ├── models/
│   │   ├── __init__.py
│   │   ├── architecture.py                 # Architecture models
│   │   ├── hazop_data.py                   # Function, Guideword, Hazard models
│   │   └── hazard_mapping.py               # Override models
│   ├── repos/
│   │   ├── __init__.py
│   │   ├── architecture_repo.py            # Architecture database operations
│   │   ├── hazop_data_repo.py              # HAZOP data database operations
│   │   └── hazard_mapping_repo.py          # Override database operations
│   ├── services/
│   │   ├── __init__.py
│   │   ├── architecture_service.py         # Architecture business logic
│   │   ├── hazop_data_service.py           # HAZOP data business logic
│   │   ├── semantic_matching_service.py    # AI matching logic
│   │   ├── hazard_mapping_service.py       # Override logic
│   │   └── upload_processors.py            # Excel/Image processing
│   ├── __init__.py
│   ├── config.py                           # Configuration settings
│   ├── db.py                               # Database connection
│   ├── deps.py                             # Dependency injection
│   └── main.py                             # FastAPI application
├── .env                                    # Environment variables (create from .env.example)
├── .env.example                            # Example environment configuration
├── .gitignore                              # Git ignore rules
├── README.md                               # This file
└── requirements.txt                        # Python dependencies
```

---

## 🔌 API Endpoints

### Architecture Management

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/architecture/upload` | Upload architecture file |
| GET | `/api/v1/architecture/study/{study_id}` | Get all architectures for study |
| GET | `/api/v1/architecture/{id}` | Get specific architecture with file |
| PATCH | `/api/v1/architecture/{id}/visibility` | Toggle show/hide |
| GET | `/api/v1/architecture/study/{study_id}/visible` | Get visible architecture |
| DELETE | `/api/v1/architecture/{id}` | Delete architecture |

### Functions Management

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/hazop-data/functions/manual` | Manual entry (JSON) |
| POST | `/api/v1/hazop-data/functions/excel` | Excel upload |
| POST | `/api/v1/hazop-data/functions/image` | Image OCR upload |
| GET | `/api/v1/hazop-data/functions/study/{study_id}` | Get all functions |
| GET | `/api/v1/hazop-data/functions/{id}` | Get specific function |
| PATCH | `/api/v1/hazop-data/functions/{id}` | Update function |
| DELETE | `/api/v1/hazop-data/functions/{id}` | Delete function |

### Guidewords Management

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/hazop-data/guidewords/manual` | Manual entry (JSON) |
| POST | `/api/v1/hazop-data/guidewords/excel` | Excel upload |
| POST | `/api/v1/hazop-data/guidewords/image` | Image OCR upload |
| GET | `/api/v1/hazop-data/guidewords/study/{study_id}` | Get all guidewords |
| GET | `/api/v1/hazop-data/guidewords/{id}` | Get specific guideword |
| PATCH | `/api/v1/hazop-data/guidewords/{id}` | Update guideword |
| DELETE | `/api/v1/hazop-data/guidewords/{id}` | Delete guideword |

### Hazards Management

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/hazop-data/hazards/manual` | Manual entry (JSON) |
| POST | `/api/v1/hazop-data/hazards/excel` | Excel upload |
| POST | `/api/v1/hazop-data/hazards/image` | Image OCR upload |
| GET | `/api/v1/hazop-data/hazards/study/{study_id}` | Get all hazards |
| GET | `/api/v1/hazop-data/hazards/{id}` | Get specific hazard |
| PATCH | `/api/v1/hazop-data/hazards/{id}` | Update hazard |
| DELETE | `/api/v1/hazop-data/hazards/{id}` | Delete hazard |

### Semantic Matching

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/semantic-matching/match-hazards` | Pure semantic matching |
| GET | `/api/v1/semantic-matching/match-hazards-smart` | Semantic + LLM fallback |
| GET | `/api/v1/semantic-matching/match-hazards-with-override` | Check override first, then AI |
| POST | `/api/v1/semantic-matching/precompute-embeddings` | Pre-cache embeddings |

### Manual Overrides

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/hazard-mapping/override` | Create override |
| GET | `/api/v1/hazard-mapping/override/{study_id}/{function_id}/{guideword_id}` | Get specific override |
| GET | `/api/v1/hazard-mapping/overrides/{study_id}` | Get all overrides |
| PATCH | `/api/v1/hazard-mapping/override/{id}` | Update override |
| DELETE | `/api/v1/hazard-mapping/override/{study_id}/{function_id}/{guideword_id}` | Delete override |

### System

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | Root endpoint |
| GET | `/health` | Health check |

---

## 📊 Data Formats

### Excel Upload Format

**Functions (`functions.xlsx`):**
```
| Function ID | Function Name        |
|-------------|----------------------|
| F001        | Control Temperature  |
| F002        | Monitor Pressure     |
```

**Guidewords (`guidewords.xlsx`):**
```
| Guideword ID | Guideword Name |
|--------------|----------------|
| GW001        | No             |
| GW002        | More           |
| GW003        | Less           |
```

**Hazards (`hazards.xlsx`):**
```
| Hazard ID | Hazard Name |
|-----------|-------------|
| H001      | Fire        |
| H002      | Explosion   |
| H003      | Leak        |
```

### JSON Format (Manual Entry)

**Function:**
```json
{
  "hazop_study_id": "study-001",
  "function_id": "F001",
  "name": "Control Temperature",
  "order": 1
}
```

**Guideword:**
```json
{
  "hazop_study_id": "study-001",
  "guideword_id": "GW001",
  "name": "No",
  "order": 1
}
```

**Hazard:**
```json
{
  "hazop_study_id": "study-001",
  "hazard_id": "H001",
  "name": "Fire",
  "order": 1
}
```

---

## 🧠 Semantic Matching

### How It Works

1. **Text → Vectors:** Converts text to 384-dimensional embeddings
2. **Combination:** Merges Function + Guideword semantically
3. **Similarity:** Calculates cosine similarity with hazards
4. **Ranking:** Sorts by relevance score (0-1)
5. **Filtering:** Applies absolute + relative thresholds

### Example

**Input:**
- Function: "Control Temperature"
- Guideword: "More"

**Process:**
```
"Control Temperature" + "More" 
→ "Excessive Control Temperature"
→ Vector [0.23, -0.45, 0.67, ..., 0.12]

Compare with:
"Overheating" → Similarity: 0.85 ✓
"Fire" → Similarity: 0.78 ✓
"Leak" → Similarity: 0.25 ✗
```

**Output:**
```json
[
  {"hazard_id": "H001", "hazard_name": "Overheating", "similarity_score": 0.85},
  {"hazard_id": "H003", "hazard_name": "Fire", "similarity_score": 0.78}
]
```

### Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `absolute_threshold` | float | 0.3 | Minimum similarity score (0-1) |
| `relative_threshold` | float | 0.3 | Range from best match |
| `top_k` | int | 10 | Maximum results to return |
| `use_llm_fallback` | bool | true | Enable LLM for no matches |

### Threshold Strategies

**Absolute Threshold:**
```
Keep if: similarity >= 0.3
```

**Relative Threshold (Adaptive):**
```
Best match: 0.85
Dynamic threshold: 0.85 - 0.3 = 0.55
Keep if: similarity >= max(0.3, 0.55) = 0.55
```

---

## 🎯 Manual Overrides

### Priority System

When fetching hazards for a Function+Guideword pair:

1. **Manual Override** (if exists) → Use that
2. **Semantic Matching** (if no override) → Use AI
3. **LLM Fallback** (if no AI matches) → Use LLM

### Use Cases

**Scenario 1: Reject AI Suggestion**
```
AI suggests: "Fire", "Explosion"
User overrides: "Overheating" only
Reason: "Fire is too extreme for this scenario"
```

**Scenario 2: Add Multiple Hazards**
```
AI suggests: "Overheating"
User overrides: "Overheating", "Fire", "Thermal Runaway"
Reason: "All three are relevant for this critical function"
```

**Scenario 3: No Good AI Match**
```
AI finds: Nothing above threshold
User creates: Custom mapping with "Documentation Error"
Reason: "Administrative function requires procedural hazards"
```

---

## 🔧 Troubleshooting

### Issue: Server won't start

**Error: `MONGODB_URL not set`**
```bash
# Solution: Create .env file with MongoDB configuration
cp .env.example .env
# Edit .env and set MONGODB_URL
```

**Error: `Cannot import name 'hazop_data'`**
```bash
# Solution: Ensure all __init__.py files exist
touch app/__init__.py
touch app/api/__init__.py
touch app/api/v1/__init__.py
```

---

### Issue: OCR not working

**Error: `TesseractNotFoundError`**
```bash
# Solution 1: Add Tesseract to PATH (Windows)
# Add C:\Program Files\Tesseract-OCR to system PATH

# Solution 2: Set in .env file
TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe

# Verify installation
tesseract --version
```

---

### Issue: MongoDB connection failed

**Error: `ServerSelectionTimeoutError`**
```bash
# Solution: Start MongoDB service

# Windows:
net start MongoDB

# macOS:
brew services start mongodb-community

# Linux:
sudo systemctl start mongod

# Verify MongoDB is running
mongo --eval "db.version()"
```

---

### Issue: PyTorch installation fails

**Error: `Could not find torch==2.1.2`**
```bash
# Solution: Use compatible version for Python 3.12
pip install torch==2.5.1

# Or reinstall from requirements.txt
pip install -r requirements.txt
```

---

### Issue: Poor OCR accuracy

**Problem: Extracted data is incorrect**

**Solutions:**
1. Use high-resolution images (300+ DPI)
2. Ensure good contrast (black text on white background)
3. Use clear, readable fonts
4. Avoid rotated or skewed images
5. Consider using Excel upload instead for better accuracy

---

### Issue: No hazards matched

**Problem: Semantic matching returns empty**

**Reasons & Solutions:**

1. **No hazards defined yet**
   - Upload hazards first using Excel/Image/Manual

2. **Thresholds too high**
   - Lower `absolute_threshold` to 0.2
   - Increase `relative_threshold` to 0.4

3. **Wrong domain hazards**
   - Ensure hazards are relevant to your functions
   - Example: Don't use IT hazards for chemical process functions

4. **Use LLM fallback**
   - Set `use_llm_fallback=true`
   - Configure `ANTHROPIC_API_KEY` in `.env`

---

### Issue: Duplicate ID errors

**Error: `Functions with IDs ['F001'] already exist`**

**Solution:**
```bash
# Option 1: Use different IDs
F001 → F004

# Option 2: Delete existing and re-upload
DELETE /api/v1/hazop-data/functions/{id}

# Option 3: Update existing instead
PATCH /api/v1/hazop-data/functions/{id}
```

---

## 🧪 Testing

### Manual Testing

Use the Swagger UI for interactive testing:
```
http://127.0.0.1:5003/docs
```

### Health Check
```bash
curl http://127.0.0.1:5003/health
```

Expected:
```json
{"status": "healthy", "service": "hazop"}
```

### Test Semantic Matching
```bash
# 1. Upload some functions
curl -X POST "http://127.0.0.1:5003/api/v1/hazop-data/functions/manual" \
  -H "Content-Type: application/json" \
  -d '{
    "hazop_study_id": "test-001",
    "uploaded_by": "tester",
    "functions": [
      {"hazop_study_id": "test-001", "function_id": "F001", "name": "Control Temperature"}
    ]
  }'

# 2. Upload some guidewords
curl -X POST "http://127.0.0.1:5003/api/v1/hazop-data/guidewords/manual" \
  -H "Content-Type: application/json" \
  -d '{
    "hazop_study_id": "test-001",
    "uploaded_by": "tester",
    "guidewords": [
      {"hazop_study_id": "test-001", "guideword_id": "GW001", "name": "More"}
    ]
  }'

# 3. Upload some hazards
curl -X POST "http://127.0.0.1:5003/api/v1/hazop-data/hazards/manual" \
  -H "Content-Type: application/json" \
  -d '{
    "hazop_study_id": "test-001",
    "uploaded_by": "tester",
    "hazards": [
      {"hazop_study_id": "test-001", "hazard_id": "H001", "name": "Overheating"},
      {"hazop_study_id": "test-001", "hazard_id": "H002", "name": "Fire"}
    ]
  }'

# 4. Test semantic matching
curl "http://127.0.0.1:5003/api/v1/semantic-matching/match-hazards-with-override?hazop_study_id=test-001&function_id=F001&guideword_id=GW001"
```

---

## 📈 Performance Considerations

### Optimization Tips

1. **Pre-compute Embeddings**
```bash
   POST /api/v1/semantic-matching/precompute-embeddings?hazop_study_id=study-001
```
   - Speeds up subsequent matching requests
   - Recommended after bulk data uploads

2. **Adjust Result Limits**
```
   top_k=5  # Return fewer results for faster response
```

3. **Database Indexing**
   - MongoDB automatically indexes `_id`
   - Consider adding indexes on frequently queried fields

4. **Disable LLM Fallback**
```
   use_llm_fallback=false  # Faster, no API calls
```

### Expected Performance

| Operation | Time | Notes |
|-----------|------|-------|
| Upload Excel (10 items) | ~100ms | Parsing + validation |
| OCR Image | ~500ms | Depends on image quality |
| Semantic Matching | ~50-200ms | Cached embeddings |
| LLM Fallback | ~1-2s | Only when needed |
| Manual Override | ~50ms | Database operation |

---

## 🔐 Security Considerations

### Environment Variables

- Never commit `.env` file to version control
- Use strong MongoDB credentials in production
- Rotate API keys regularly

### API Security (Recommendations)
```python
# Add authentication middleware (not included by default)
# Add rate limiting
# Add input sanitization for user-provided fields
# Use HTTPS in production
```

### Data Privacy

- Hazard data may be sensitive
- Architecture diagrams may contain proprietary information
- Consider encrypting sensitive fields in database

---

## 🚢 Deployment

### Docker (Recommended)
```dockerfile
# Dockerfile example
FROM python:3.12-slim

# Install Tesseract
RUN apt-get update && apt-get install -y tesseract-ocr

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "5003"]
```

Build and run:
```bash
docker build -t hazop-backend .
docker run -p 5003:5003 --env-file .env hazop-backend
```

### Cloud Deployment

**Environment-specific settings:**
```python
# Update config.py for production
MONGODB_URL = os.getenv("MONGODB_ATLAS_URL")  # Cloud MongoDB
ALLOWED_ORIGINS = ["https://yourdomain.com"]  # Production frontend
```

---

## 📝 License

[Your License Here]

---

## 👥 Contributing

Contributions are welcome! Please follow these guidelines:

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

### Development Setup
```bash
# Install development dependencies
pip install -r requirements-dev.txt

# Run tests
pytest

# Format code
black app/
isort app/

# Lint
flake8 app/
```

---

## 📞 Support

For issues and questions:
- **GitHub Issues:** [Link to your repo issues]
- **Email:** [your-email@example.com]
- **Documentation:** http://127.0.0.1:5003/docs

---

## 🙏 Acknowledgments

- **FastAPI** - Modern web framework
- **Sentence Transformers** - Semantic embeddings
- **Tesseract OCR** - Image text extraction
- **MongoDB** - Database solution
- **Anthropic Claude** - LLM capabilities

---

## 📚 Additional Resources

### HAZOP Methodology
- [HAZOP Guide](https://www.aiche.org/ccps/resources/publications/books/guidelines-hazard-evaluation-procedures)
- [IEC 61882 Standard](https://webstore.iec.ch/publication/6029)

### API Development
- [FastAPI Documentation](https://fastapi.tiangolo.com/)
- [MongoDB Motor Documentation](https://motor.readthedocs.io/)

### AI/ML
- [Sentence Transformers](https://www.sbert.net/)
- [Hugging Face Models](https://huggingface.co/models)

---

## 🗺️ Roadmap

### Current Version: 1.0.0
- ✅ Core CRUD operations
- ✅ Multiple upload methods
- ✅ Semantic matching
- ✅ Manual overrides
- ✅ LLM fallback

### Future Enhancements
- [ ] Real-time collaboration (WebSocket)
- [ ] Export to Excel/PDF reports
- [ ] Advanced analytics dashboard
- [ ] Multi-language support
- [ ] Machine learning model fine-tuning
- [ ] Integration with other safety systems

---

**Built with ❤️ for Safety Engineers**