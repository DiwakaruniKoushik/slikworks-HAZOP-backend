# HAZOP Analysis Service

HAZOP (Hazard and Operability Study) microservice for the SLIKWORKS platform.

## Setup

1. Create virtual environment:
   \`\`\`bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   \`\`\`

2. Install dependencies:
   \`\`\`bash
   pip install -r requirements.txt
   \`\`\`

3. Configure environment:
   \`\`\`bash
   cp .env.example .env
   # Edit .env with your configuration
   \`\`\`

4. Run the service:
   \`\`\`bash
   uvicorn app.main:app --reload --port 5003
   \`\`\`

## API Documentation

Once running, visit:
- Swagger UI: http://127.0.0.1:5003/docs
- ReDoc: http://127.0.0.1:5003/redoc