
import os
import msal
import requests
from dotenv import load_dotenv

load_dotenv()

TENANT_ID = os.environ["MICROSOFT_TENANT_ID"]
CLIENT_ID = os.environ["MICROSOFT_CLIENT_ID"]
CLIENT_SECRET = os.environ["MICROSOFT_CLIENT_SECRET"]
SENDER_EMAIL = os.environ["MICROSOFT_SENDER_EMAIL"]

app = msal.ConfidentialClientApplication(
    CLIENT_ID,
    authority=f"https://login.microsoftonline.com/{TENANT_ID}",
    client_credential=CLIENT_SECRET,
)

result = app.acquire_token_for_client(
    scopes=["https://graph.microsoft.com/.default"]
)

if "access_token" not in result:
    print("Authentication failed:")
    print(result.get("error_description"))
    raise SystemExit(1)

print("Microsoft Graph authentication successful.")

url = (
    f"https://graph.microsoft.com/v1.0/"
    f"users/{SENDER_EMAIL}/sendMail"
)

payload = {
    "message": {
        "subject": "BizSuite - Email Integration Test",
        "body": {
            "contentType": "HTML",
            "content": """
                <h2>BizSuite Email Service</h2>
                <p>Microsoft Graph integration test.</p>
                <p>Regards,<br>TechNext</p>
            """,
        },
        "toRecipients": [
            {
                "emailAddress": {
                    "address": SENDER_EMAIL
                }
            }
        ],
    },
    "saveToSentItems": True,
}

response = requests.post(
    url,
    headers={
        "Authorization": f"Bearer {result['access_token']}",
        "Content-Type": "application/json",
    },
    json=payload,
    timeout=30,
)

if response.status_code == 202:
    print("SUCCESS: Email accepted by Microsoft Graph.")
else:
    print("FAILED:", response.status_code)
    print(response.text)
