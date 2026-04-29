from fastapi import FastAPI, UploadFile, File, HTTPException, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional
import os
from dotenv import load_dotenv
import google.generativeai as genai
from supabase import create_client, Client

load_dotenv()

app = FastAPI(title="CappyTax API")

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize Gemini
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel('gemini-1.5-flash')
else:
    print("Warning: GEMINI_API_KEY not found in environment variables.")

# Initialize Supabase
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
supabase: Client = None
if SUPABASE_URL and SUPABASE_KEY:
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
else:
    print("Warning: Supabase credentials not found in environment variables.")

# Dependency to get current user from Supabase token
async def get_current_user(authorization: Optional[str] = Header(None)):
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization header")
    
    if not supabase:
        raise HTTPException(status_code=500, detail="Supabase not configured")

    try:
        # Expected format: "Bearer <token>"
        token = authorization.replace("Bearer ", "")
        user = supabase.auth.get_user(token)
        return user.user
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {str(e)}")

@app.get("/")
async def root():
    return {"message": "Welcome to CappyTax API", "status": "running"}

@app.post("/scan-receipt")
async def scan_receipt(file: UploadFile = File(...), user: Optional[dict] = Depends(get_current_user)):
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=500, detail="Gemini API not configured")
    
    try:
        # Read file content
        image_data = await file.read()
        
        # Prepare image for Gemini
        image_part = {
            "mime_type": file.content_type,
            "data": image_data
        }
        
        prompt = """
        Extract the following information from this receipt image in JSON format. 
        If the language is Thai, translate the values to English where appropriate but keep store names as is.
        
        Fields to extract:
        - store_name: Name of the shop/merchant
        - date: Date of transaction (YYYY-MM-DD)
        - amount: Total amount (Number)
        - tax_id: Tax Identification Number of the merchant (if available)
        - category: Categorize this receipt into one of these Thai tax categories:
            1. 'Insurance' (Life/Health insurance)
            2. 'Education' (Books, tuition, school supplies)
            3. 'Government_Project' (e.g., Easy E-Receipt, Shop Dee Mee Kuen)
            4. 'Donation' (Charity, temple, etc.)
            5. 'General' (Default category)
        - is_tax_invoice: Boolean, true if it's a full tax invoice (ใบกำกับภาษีเต็มรูปแบบ), false if it's just a regular slip.
        
        Return ONLY the JSON object.
        """
        
        response = model.generate_content([prompt, image_part])
        
        # Extract JSON from response text
        import json
        import re
        
        response_text = response.text
        json_match = re.search(r'\{.*\}', response_text, re.DOTALL)
        if json_match:
            extracted_data = json.loads(json_match.group())
            
            # Save to Supabase if user is logged in
            if user and supabase:
                data_to_save = {
                    "user_id": user.id,
                    "store_name": extracted_data.get("store_name"),
                    "transaction_date": extracted_data.get("date"),
                    "amount": extracted_data.get("amount"),
                    "tax_id": extracted_data.get("tax_id"),
                    "category": extracted_data.get("category"),
                    "is_tax_invoice": extracted_data.get("is_tax_invoice")
                }
                supabase.table("receipts").insert(data_to_save).execute()

            return {
                "status": "success",
                "data": extracted_data
            }
        else:
            return {
                "status": "error",
                "message": "Could not parse JSON from AI response",
                "raw_response": response_text
            }

    except Exception as e:
        print(f"Error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/upload-etax")
async def upload_etax(file: UploadFile = File(...), user: Optional[dict] = Depends(get_current_user)):
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=500, detail="Gemini API not configured")
    
    try:
        content = await file.read()
        
        # Determine if it's a PDF or image
        mime_type = file.content_type
        if mime_type not in ["application/pdf", "image/jpeg", "image/png"]:
            raise HTTPException(status_code=400, detail="Unsupported file type. Use PDF or Image.")

        part = {
            "mime_type": mime_type,
            "data": content
        }
        
        prompt = """
        This is a Thai E-Tax Invoice (ใบกำกับภาษีอิเล็กทรอนิกส์). 
        Extract the transaction details in JSON format:
        - store_name
        - date (YYYY-MM-DD)
        - total_amount
        - tax_id
        - is_etax: true
        
        Return ONLY the JSON object.
        """
        
        response = model.generate_content([prompt, part])
        
        import json
        import re
        json_match = re.search(r'\{.*\}', response.text, re.DOTALL)
        if json_match:
            extracted_data = json.loads(json_match.group())
            # Save logic (similar to scan-receipt)
            if user and supabase:
                supabase.table("receipts").insert({
                    "user_id": user.id,
                    "store_name": extracted_data.get("store_name"),
                    "transaction_date": extracted_data.get("date"),
                    "amount": extracted_data.get("total_amount"),
                    "tax_id": extracted_data.get("tax_id"),
                    "category": "Government_Project", # Often these are for tax projects
                    "is_tax_invoice": True
                }).execute()
            
            return {"status": "success", "data": extracted_data}
        else:
            return {"status": "error", "message": "Failed to parse E-Tax invoice"}

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/tax-settings")
async def get_tax_settings(user: dict = Depends(get_current_user)):
    if not supabase:
        raise HTTPException(status_code=500, detail="Supabase not configured")
    try:
        response = supabase.table("tax_settings").select("*").eq("user_id", user.id).single().execute()
        return {"status": "success", "data": response.data}
    except Exception:
        # Return default if not set
        return {"status": "success", "data": {"annual_income": 0, "tax_year": 2024}}

@app.post("/tax-settings")
async def update_tax_settings(settings: dict, user: dict = Depends(get_current_user)):
    if not supabase:
        raise HTTPException(status_code=500, detail="Supabase not configured")
    try:
        settings["user_id"] = user.id
        supabase.table("tax_settings").upsert(settings).execute()
        return {"status": "success", "message": "Settings updated"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/summary")
async def get_summary(user: dict = Depends(get_current_user)):
    if not supabase:
        raise HTTPException(status_code=500, detail="Supabase not configured")
    
    try:
        # Fetch receipts safely
        try:
            receipts_res = supabase.table("receipts").select("*").eq("user_id", user.id).execute()
            receipts = receipts_res.data if receipts_res else []
        except Exception as e:
            print(f"Error fetching receipts: {e}")
            receipts = []
        
        # Fetch settings safely
        try:
            settings_res = supabase.table("tax_settings").select("*").eq("user_id", user.id).maybe_single().execute()
            settings = settings_res.data if (settings_res and settings_res.data) else {"annual_income": 0}
        except Exception as e:
            print(f"Error fetching settings: {e}")
            settings = {"annual_income": 0}
        
        # Simple aggregation
        summary = {
            "total_count": len(receipts),
            "total_spent": sum(item["amount"] for item in receipts if item["amount"]),
            "tax_savings_estimate": 0,
            "categories": {}
        }
        
        # Thai Tax Rules (Simplified for MVP)
        # Assuming a flat 15% average tax bracket for estimation if income is set
        income = settings.get("annual_income", 0)
        tax_rate = 0.15 # Default estimation rate
        if income > 1000000: tax_rate = 0.25
        elif income > 500000: tax_rate = 0.20
        elif income > 300000: tax_rate = 0.10
        elif income <= 150000: tax_rate = 0.0

        for item in receipts:
            cat = item["category"] or "General"
            amount = item["amount"] or 0
            summary["categories"][cat] = summary["categories"].get(cat, 0) + amount
            
            # Estimate savings based on category
            # (Note: Thai tax law has caps, e.g., 100k for insurance)
            if cat == "Insurance":
                summary["tax_savings_estimate"] += amount * tax_rate
            elif cat == "Education":
                summary["tax_savings_estimate"] += amount * tax_rate
            elif cat == "Government_Project":
                summary["tax_savings_estimate"] += amount * tax_rate
            
        return {
            "status": "success",
            "data": summary
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
