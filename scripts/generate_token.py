#!/usr/bin/env python3
"""
Robinhood Token Generator
=========================
Run this script LOCALLY on your computer to authenticate with Robinhood.
When prompted, approve the login on your phone.
Then copy the generated token to your cloud host (e.g. Render).

Usage:
    python scripts/generate_token.py
"""

import os
import base64
import robin_stocks.robinhood as rh

# Token file location
TOKEN_PATH = os.path.join(os.path.expanduser("~"), ".tokens", "robinhood.pickle")

def main():
    print("=" * 60)
    print("🔐 ROBINHOOD TOKEN GENERATOR")
    print("=" * 60)
    print()
    print("This script will log you into Robinhood and generate a token")
    print("that you can use on your cloud host (no repeated 2FA needed).")
    print()
    
    # Get credentials
    username = input("Enter your Robinhood email: ").strip()
    password = input("Enter your Robinhood password: ").strip()
    
    print()
    print("📱 Logging in... CHECK YOUR PHONE for the approval notification!")
    print("   Tap 'Yes' when Robinhood asks if the login was you.")
    print()
    
    try:
        # Login - this will trigger the phone approval
        result = rh.authentication.login(
            username,
            password,
            store_session=True,
            expiresIn=86400*30  # Request 30-day token
        )
        
        if result:
            print("✅ Login successful!")
            print()
            
            # Read and encode the token
            if os.path.exists(TOKEN_PATH):
                with open(TOKEN_PATH, 'rb') as f:
                    token_data = f.read()
                
                token_b64 = base64.b64encode(token_data).decode('utf-8')
                
                print("=" * 60)
                print("📋 YOUR ROBINHOOD TOKEN (copy everything between the lines):")
                print("=" * 60)
                print()
                print(token_b64)
                print()
                print("=" * 60)
                print()
                print("📝 NEXT STEPS:")
                print("1. Copy the token above (the long string of letters/numbers)")
                print("2. Go to Render → your service → Environment")
                print("3. Add a new variable:")
                print("   Name:  ROBINHOOD_TOKEN")
                print("   Value: <paste the token>")
                print("4. Save and redeploy the service")
                print()
                print("✅ Done! Your bot will now use this token to login")
                print("   without needing 2FA approval.")
                print()
            else:
                print("⚠️ Token file not found at:", TOKEN_PATH)
                
        else:
            print("❌ Login failed - no result returned")
            
    except Exception as e:
        print(f"❌ Error: {e}")
        print()
        print("Make sure you approved the login on your phone!")

if __name__ == '__main__':
    main()
