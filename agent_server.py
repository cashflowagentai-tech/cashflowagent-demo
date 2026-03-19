"""
cashflowagent.ai — Flask Agent Backend
Production-ready version for Railway/Render deployment

Environment variables (set in Railway/Render dashboard):
  GMAIL_USER          your Gmail address
  GMAIL_APP_PASSWORD  Gmail app password (no spaces)
  DEMO_MODE           true or false
  TEST_EMAIL          address to receive demo emails
  ANTHROPIC_API_KEY   Claude API key (optional)
  OPENAI_API_KEY      OpenAI key (optional)
"""

from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import json, os, datetime, time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=BASE_DIR, static_url_path="")
CORS(app)

# ══════════════════════════════════════════════════════════════════
# CONFIG — reads from environment variables (set in Railway dashboard)
# ══════════════════════════════════════════════════════════════════

GMAIL_USER         = os.environ.get("GMAIL_USER",         "")
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")
DEMO_MODE          = os.environ.get("DEMO_MODE",          "true").lower() == "true"
TEST_EMAIL         = os.environ.get("TEST_EMAIL",         "")
ANTHROPIC_API_KEY  = os.environ.get("ANTHROPIC_API_KEY",  "")
OPENAI_API_KEY     = os.environ.get("OPENAI_API_KEY",     "")

# Run history stored in /tmp on cloud (resets on redeploy — fine for demo)
HISTORY_FILE = os.environ.get("HISTORY_FILE", os.path.join("/tmp", "run_history.json"))

# ══════════════════════════════════════════════════════════════════
# TOUCHPOINT DEFINITIONS
# ══════════════════════════════════════════════════════════════════

TOUCHPOINT_CONTEXT = {
    "T1": "This is the FIRST outreach — invoice is not yet overdue or just became due. Be warm, helpful, and assume good faith. Remind them of the upcoming or recent due date. Keep it friendly and brief.",
    "T2": "Invoice is 1-7 days past due. This is a gentle nudge — assume it may have slipped through. Be polite and give them an easy out ('if you've already sent payment, please disregard').",
    "T3": "Invoice is 8-14 days past due. Shift to a more neutral, professional tone. Express that you haven't received payment yet and ask them to reach out if there's an issue.",
    "T4": "Invoice is 15-29 days past due — second formal notice. Be firm but professional. State clearly that immediate payment is required. Mention potential next steps without being threatening.",
    "T5": "Invoice is 30-44 days past due. Escalate urgency. Make clear that this requires immediate attention. Mention that continued non-payment may impact their account and future orders.",
    "T6": "Invoice is 45-59 days past due — final notice before collections. Be direct and serious. Give a specific deadline (5 business days) before referral to collections department.",
    "T7": "Invoice is 60-89 days past due — collections warning. Be very firm. State that the account is being reviewed for collections referral. Last chance to resolve before formal action.",
    "T8": "Invoice is 90+ days past due — legal action notice. Formal and serious tone. State that legal proceedings are being initiated. This is the final communication before legal action.",
}

DEFAULT_TONES = {
    "T1": "Friendly", "T2": "Friendly", "T3": "Neutral",
    "T4": "Firm",     "T5": "Firm",     "T6": "Urgent",
    "T7": "Urgent",   "T8": "Legal",
}

# ══════════════════════════════════════════════════════════════════
# EMAIL TEMPLATES (fallback when no LLM key)
# ══════════════════════════════════════════════════════════════════

TEMPLATES = {
    "T1": {
        "subject": "Friendly Reminder: Invoice {inv_id} Due Soon",
        "body": """Hi {contact},

I hope this message finds you well! I'm reaching out with a friendly reminder that invoice {inv_id} for ${amount:,.2f} is coming due on {due_date}.

If you have any questions about the invoice or need any documentation from our end, please don't hesitate to reach out — we're happy to help.

Thank you so much for your continued partnership. We truly value your business!

Warm regards,
AR Team
cashflowagent.ai"""
    },
    "T2": {
        "subject": "Quick Reminder: Invoice {inv_id} Was Due {due_date}",
        "body": """Hi {contact},

Just a quick follow-up — invoice {inv_id} for ${amount:,.2f} was due on {due_date} and we haven't received payment yet.

We completely understand things get busy! If payment has already been sent, please disregard this message. If not, we'd appreciate it if you could process it at your earliest convenience.

If there's anything we can do to make the payment process easier, please let us know.

Best regards,
AR Team
cashflowagent.ai"""
    },
    "T3": {
        "subject": "Invoice {inv_id} — Payment Past Due",
        "body": """Hi {contact},

I'm following up on invoice {inv_id} for ${amount:,.2f}, which was due on {due_date}. We have not yet received payment.

If there's a question or concern about the invoice, we'd love to hear from you so we can resolve it quickly. Otherwise, please arrange payment at your earliest convenience.

Thank you for your attention to this matter.

Regards,
AR Team
cashflowagent.ai"""
    },
    "T4": {
        "subject": "Second Notice: Invoice {inv_id} — Immediate Payment Required",
        "body": """Hi {contact},

This is our second notice regarding invoice {inv_id} for ${amount:,.2f}, which was due on {due_date}.

Despite our previous reminder, payment has not been received. We ask that you please remit payment immediately or contact us to discuss payment arrangements.

Continued delays may affect your account status and ability to place future orders with us.

Please respond to this email or call us directly to resolve this matter promptly.

Regards,
AR Team
cashflowagent.ai"""
    },
    "T5": {
        "subject": "Urgent: Invoice {inv_id} — Immediate Action Required",
        "body": """Hi {contact},

Invoice {inv_id} for ${amount:,.2f} (due {due_date}) remains significantly overdue and requires your immediate attention.

We have made several attempts to collect on this invoice without success. At this stage, we must insist on full payment or a confirmed payment plan within the next 5 business days.

Failure to respond may result in your account being placed on hold and the balance being escalated for further action.

Please contact us immediately to resolve this matter.

AR Team
cashflowagent.ai"""
    },
    "T6": {
        "subject": "Final Notice: Invoice {inv_id} — Collections in 5 Business Days",
        "body": """Hi {contact},

This is a final notice regarding invoice {inv_id} for ${amount:,.2f}, which has been outstanding since {due_date}.

If we do not receive full payment or hear from you within 5 business days of this notice, we will have no choice but to refer this account to our collections department.

To avoid this outcome, please contact us immediately to arrange payment.

AR Team
cashflowagent.ai"""
    },
    "T7": {
        "subject": "Collections Referral Pending: Invoice {inv_id}",
        "body": """Hi {contact},

Your account is currently under review for referral to our collections department due to non-payment of invoice {inv_id} (${amount:,.2f}, due {due_date}).

This is your final opportunity to resolve this balance directly with us before formal collections proceedings begin.

Contact us immediately to avoid further action.

AR Team
cashflowagent.ai"""
    },
    "T8": {
        "subject": "Legal Action Notice: Invoice {inv_id}",
        "body": """Dear {contact},

Despite multiple attempts over an extended period to collect payment for invoice {inv_id} in the amount of ${amount:,.2f} (due {due_date}), we have received no payment or satisfactory response.

We are now initiating formal legal proceedings to recover the outstanding balance.

If you wish to resolve this matter before legal action is finalized, please contact us within 48 hours.

Legal/AR Team
cashflowagent.ai"""
    },
}

# ══════════════════════════════════════════════════════════════════
# LLM EMAIL DRAFTING
# ══════════════════════════════════════════════════════════════════

def draft_with_llm(invoice, touchpoint, tone):
    context     = TOUCHPOINT_CONTEXT.get(touchpoint, TOUCHPOINT_CONTEXT["T3"])
    days_over   = invoice.get("daysOverdue", 0)
    pay_history = invoice.get("payHistory", "Unknown payment history")
    sentiment   = invoice.get("sentiment", "unknown")

    system_prompt = """You are Sarah, a professional but empathetic Accounts Receivable specialist at cashflowagent.ai.
You write clear, well-structured collection emails on behalf of your clients to their customers.
Your emails are professional, human, and appropriately escalate in tone based on the touchpoint stage.
You never sound robotic or templated — each email feels personally written.
Always sign off as: AR Team / cashflowagent.ai"""

    user_prompt = f"""Write a {tone} accounts receivable collections email for the following situation:

TOUCHPOINT STAGE: {touchpoint}
CONTEXT: {context}

INVOICE DETAILS:
- Customer Company: {invoice.get('customer', 'Customer')}
- Contact Name: {invoice.get('contact', 'Team')}
- Invoice Number: {invoice.get('id', 'N/A')}
- Amount Due: ${float(invoice.get('amount', 0)):,.2f}
- Due Date: {invoice.get('due', 'N/A')}
- Days Overdue: {days_over} days
- Customer Payment History: {pay_history}
- Customer Sentiment: {sentiment}

GUIDELINES:
- Address the contact by first name only
- Keep the body between 3-5 short paragraphs
- Do not use bullet points
- Sound human and professional, not robotic
- Tone should be: {tone}
- Include a clear call to action

Return a JSON object with exactly two keys:
- "subject": a concise, professional email subject line (no more than 10 words)
- "body": the full email body text (plain text, use \\n for line breaks between paragraphs)"""

    if ANTHROPIC_API_KEY.startswith("sk-ant-"):
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
            msg = client.messages.create(
                model="claude-3-5-haiku-20241022",
                max_tokens=1500,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}]
            )
            raw = msg.content[0].text.strip()
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
            data = json.loads(raw.strip())
            print(f"    [LLM] Anthropic: '{data['subject']}'")
            return data["subject"], data["body"], "anthropic"
        except Exception as e:
            print(f"    [LLM] Anthropic failed: {e}")

    if OPENAI_API_KEY.startswith("sk-"):
        try:
            from openai import OpenAI
            client = OpenAI(api_key=OPENAI_API_KEY)
            resp = client.chat.completions.create(
                model="gpt-4o-mini", max_tokens=1500,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user",   "content": user_prompt},
                ],
                response_format={"type": "json_object"}
            )
            data = json.loads(resp.choices[0].message.content)
            print(f"    [LLM] OpenAI: '{data['subject']}'")
            return data["subject"], data["body"], "openai"
        except Exception as e:
            print(f"    [LLM] OpenAI failed: {e}")

    return None, None, None


def build_email(invoice, touchpoint, tone):
    subject, body, method = draft_with_llm(invoice, touchpoint, tone)
    if subject:
        return subject, body, method
    tpl = TEMPLATES.get(touchpoint, TEMPLATES["T3"])
    try:
        subject = tpl["subject"].format(inv_id=invoice.get("id", "N/A"), customer=invoice.get("customer", ""))
        body    = tpl["body"].format(
            contact=invoice.get("contact", "Team").split()[0],
            inv_id=invoice.get("id", "N/A"),
            amount=float(invoice.get("amount", 0)),
            due_date=invoice.get("due", "N/A"),
            customer=invoice.get("customer", "Customer"),
        )
    except Exception as e:
        print(f"    [EMAIL] Template error: {e}")
        subject = f"Payment Reminder: {invoice.get('id', 'Invoice')}"
        body    = f"Hi {invoice.get('contact', 'Team')},\n\nPlease review invoice {invoice.get('id')}.\n\nAR Team\ncashflowagent.ai"
    return subject, body, "template"


# ══════════════════════════════════════════════════════════════════
# SMTP
# ══════════════════════════════════════════════════════════════════

def send_email(to_address, subject, body, inv_id="", demo=True):
    if not GMAIL_USER or not GMAIL_APP_PASSWORD:
        return False, "Gmail not configured"
    recipient   = TEST_EMAIL if (demo and TEST_EMAIL) else to_address
    msg         = MIMEMultipart("alternative")
    msg["From"] = GMAIL_USER
    msg["To"]   = recipient
    msg["Subject"] = f"[DEMO] {subject}" if demo else subject
    text_body = body
    if demo and recipient != to_address:
        text_body += f"\n\n---\n[DEMO MODE] Original recipient: {to_address}"
    msg.attach(MIMEText(text_body, "plain"))
    print(f"    [EMAIL] → {recipient} ...", end=" ", flush=True)
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as server:
            server.starttls()
            server.login(GMAIL_USER, GMAIL_APP_PASSWORD)
            server.sendmail(GMAIL_USER, recipient, msg.as_string())
        print("✓")
        return True, f"Sent to {recipient}"
    except smtplib.SMTPAuthenticationError as e:
        print(f"✗ AUTH: {e}")
        return False, f"Gmail auth failed: {e}"
    except Exception as e:
        print(f"✗ {e}")
        return False, str(e)


def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE) as f:
                return json.load(f)
        except Exception:
            pass
    return []


def save_history(runs):
    with open(HISTORY_FILE, "w") as f:
        json.dump(runs[-50:], f, indent=2)


# ══════════════════════════════════════════════════════════════════
# ROUTES
# ══════════════════════════════════════════════════════════════════

@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "cashflowagent_demo.html")


@app.route("/api/health")
def health():
    return jsonify({
        "status":           "ok",
        "demo_mode":        DEMO_MODE,
        "gmail_configured": bool(GMAIL_USER and GMAIL_APP_PASSWORD),
        "gmail_user":       GMAIL_USER or "not set",
        "test_email":       TEST_EMAIL or "not set",
        "llm": (
            "anthropic" if ANTHROPIC_API_KEY.startswith("sk-ant-") else
            "openai"    if OPENAI_API_KEY.startswith("sk-")        else
            "none"
        ),
    })


@app.route("/api/run", methods=["POST"])
def run_agent():
    payload   = request.get_json(force=True)
    invoices  = payload.get("invoices", [])
    overrides = payload.get("overrides", {})
    run_id    = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    started   = datetime.datetime.now().isoformat()
    actions   = []
    sent = failed = sms_q = call_q = skipped = 0

    print(f"\n{'='*50}\n[RUN {run_id}] {len(invoices)} invoices\n{'='*50}")

    for inv in invoices:
        inv_id = inv.get("id", "")
        ov     = overrides.get(inv_id, {})
        if not ov.get("active", True):
            skipped += 1
            actions.append({"invoice_id": inv_id, "customer": inv.get("customer"),
                            "action": "skipped", "reason": "Deactivated by user",
                            "timestamp": datetime.datetime.now().isoformat()})
            continue
        touchpoint = inv.get("touchpoint", "T3")
        tone       = ov.get("tone", DEFAULT_TONES.get(touchpoint, "Neutral"))
        to_addr    = ov.get("contactEmail") or inv.get("email", "")
        print(f"\n  {inv_id} | {inv.get('customer')} | {touchpoint} | {tone}")
        if ov.get("email", True):
            subject, body, method = build_email(inv, touchpoint, tone)
            ok, rmsg = send_email(to_addr, subject, body, inv_id=inv_id, demo=DEMO_MODE)
            sent   += 1 if ok else 0
            failed += 0 if ok else 1
            actions.append({
                "invoice_id": inv_id, "customer": inv.get("customer"),
                "channel": "email", "to": to_addr,
                "actual_to": TEST_EMAIL if DEMO_MODE else to_addr,
                "subject": subject or "(no subject)", "tone": tone, "method": method,
                "status": "sent" if ok else "failed",
                "error": None if ok else rmsg,
                "timestamp": datetime.datetime.now().isoformat(),
            })
            time.sleep(0.5)
        if ov.get("sms", False):
            sms_q += 1
            actions.append({"invoice_id": inv_id, "customer": inv.get("customer"),
                            "channel": "sms", "to": inv.get("phone", ""),
                            "status": "queued", "note": "Awaiting Twilio verification",
                            "timestamp": datetime.datetime.now().isoformat()})
        if ov.get("call", False):
            call_q += 1
            actions.append({"invoice_id": inv_id, "customer": inv.get("customer"),
                            "channel": "call", "to": inv.get("phone", ""),
                            "status": "queued", "note": "Call scheduling not yet integrated",
                            "timestamp": datetime.datetime.now().isoformat()})

    print(f"\n[DONE] sent:{sent} failed:{failed} sms:{sms_q} calls:{call_q} skipped:{skipped}\n")
    rec = {
        "run_id": run_id, "started_at": started,
        "completed_at": datetime.datetime.now().isoformat(),
        "demo_mode": DEMO_MODE,
        "summary": {"total": len(invoices), "emails_sent": sent, "emails_failed": failed,
                    "sms_queued": sms_q, "calls_queued": call_q, "skipped": skipped},
        "actions": actions,
    }
    runs = load_history()
    runs.append(rec)
    save_history(runs)
    return jsonify(rec)


@app.route("/api/history")
def history():
    return jsonify(list(reversed(load_history())))


@app.route("/api/test-email", methods=["POST"])
def test_email():
    ok, msg = send_email(TEST_EMAIL or GMAIL_USER,
        "cashflowagent.ai — Connection Test",
        "Your Gmail SMTP connection is working.\n\nAR Team\ncashflowagent.ai", demo=False)
    return jsonify({"success": ok, "message": msg})


# ══════════════════════════════════════════════════════════════════
# STARTUP
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print("=" * 55)
    print("  cashflowagent.ai — Agent Server")
    print("=" * 55)
    print(f"  Gmail:    {GMAIL_USER or 'NOT SET'}")
    print(f"  Demo:     {'ON → ' + (TEST_EMAIL or 'not set') if DEMO_MODE else 'OFF'}")
    llm = ("Anthropic" if ANTHROPIC_API_KEY.startswith("sk-ant-") else
           "OpenAI"    if OPENAI_API_KEY.startswith("sk-")        else "Templates")
    print(f"  LLM:      {llm}")
    print(f"  Port:     {port}")
    print("=" * 55)
    app.run(host="0.0.0.0", port=port)
