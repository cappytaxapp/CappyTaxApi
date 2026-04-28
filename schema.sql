-- Table to store scanned receipts
CREATE TABLE IF NOT EXISTS receipts (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    user_id UUID REFERENCES auth.users(id) ON DELETE CASCADE,
    store_name TEXT,
    transaction_date DATE,
    amount DECIMAL(12, 2),
    tax_id TEXT,
    category TEXT,
    is_tax_invoice BOOLEAN DEFAULT FALSE,
    image_url TEXT, -- URL to the image in Supabase Storage
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Table to store tax savings goals/dashboard data (optional for now)
CREATE TABLE IF NOT EXISTS tax_settings (
    user_id UUID REFERENCES auth.users(id) PRIMARY KEY,
    annual_income DECIMAL(15, 2),
    tax_year INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
