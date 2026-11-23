"""LangGraph pipeline that turns a raw inbound email into a logged
communication, an optional maintenance job, and a reply draft.

Graph: classify -> match -> draft -> persist -> END

The classify/draft nodes use the configured LLM when available and fall back
to deterministic keyword/template logic, so the whole flow works (and is
testable) without an API key.
"""
import re
from typing import TypedDict

from django.contrib.contenttypes.models import ContentType
from django.utils import timezone

from activity.models import Communication
from maintenance.models import Job
from portfolio.models import Landlord, Tenant

from . import llm

REPAIR_WORDS = re.compile(
    r"\b(leak|leaking|broken|boiler|no hot water|no heating|damp|mould|mold|repair|fix|"
    r"blocked|drip|smell gas|carbon monoxide|window won|door won|lock|heating|radiator|"
    r"toilet|shower|tap|socket|light (is |)out|fuse|alarm|flood|flooding|burst|"
    r"no power|no water|no electricity|pouring|ceiling (is |)(coming|falling)|sparking)\b", re.I)
RENT_WORDS = re.compile(r"\b(rent|payment|paid|arrears|balance|standing order|direct debit|"
                        r"deposit|invoice|bank transfer|housing benefit|universal credit)\b", re.I)
SPAM_WORDS = re.compile(r"\b(unsubscribe|newsletter|special offer|discount|promotion|webinar|"
                        r"marketing|no-?reply)\b", re.I)
URGENT_WORDS = re.compile(r"\b(urgent|emergency|asap|immediately|smell gas|no heating|"
                          r"carbon monoxide|burst|flood|flooding|sparking|unsafe)\b", re.I)

CATEGORIES = {"repair", "rent", "general", "spam", "other"}
URGENCIES = {"low", "normal", "high"}

CLASSIFY_SYSTEM = (
    "You triage inbound email for a UK letting agent. Answer ONLY with a JSON object: "
    '{"category": one of "repair"|"rent"|"general"|"spam"|"other", '
    '"urgency": "low"|"normal"|"high", '
    '"summary": one sentence describing what the sender wants}. '
    "Repairs and property problems are 'repair'. Anything about rent, payments, deposits or "
    "balances is 'rent'. Newsletters, marketing and noreply mail are 'spam'. "
    "Gas smells, no heating in winter, flooding, exposed wiring are urgency 'high'.")

DRAFT_SYSTEM = (
    "You write short, warm, professional email replies for a UK letting agent. "
    "Answer ONLY with a JSON object: {\"reply\": the reply text}. "
    "Plain text, no subject line, 3-6 sentences. Acknowledge the issue, say what happens next "
    "and when. Never promise exact dates or legal commitments. If a repair was reported, say a "
    "job has been logged and someone will be in touch about access.")


class EmailState(TypedDict, total=False):
    email_id: int
    company_id: int
    subject: str
    body: str
    from_addr: str
    category: str
    urgency: str
    summary: str
    ai_used: bool
    tenant_id: int | None
    draft: str


# ---- nodes -----------------------------------------------------------------


def prompt_for(company_id, base, field):
    """Base system prompt plus this company's own instructions and context."""
    from .models import AIProfile
    profile = AIProfile.objects.filter(company_id=company_id).first()
    parts = [base]
    if profile and profile.business_context.strip():
        parts.append(f"About this company:\n{profile.business_context.strip()}")
    extra = getattr(profile, field, "") if profile else ""
    if extra.strip():
        parts.append(f"Additional instructions from this company:\n{extra.strip()}")
    return "\n\n".join(parts)


def knowledge_for(company_id, query):
    """Relevant knowledge-base excerpts for a query, formatted for a prompt."""
    from .rag import retrieve
    chunks = retrieve(company_id, query)
    if not chunks:
        return ""
    excerpts = "\n---\n".join(chunks)
    return f"Relevant excerpts from this company's knowledge base:\n{excerpts}"


def classify(state: EmailState) -> EmailState:
    text = f"From: {state['from_addr']}\nSubject: {state['subject']}\n\n{state['body'][:4000]}"
    knowledge = knowledge_for(state["company_id"], f"{state['subject']}\n{state['body'][:1000]}")
    if knowledge:
        text += f"\n\n{knowledge}"
    result = llm.chat_json(prompt_for(state["company_id"], CLASSIFY_SYSTEM, "classify_instructions"), text)
    if result:
        category = result.get("category") if result.get("category") in CATEGORIES else "other"
        urgency = result.get("urgency") if result.get("urgency") in URGENCIES else "normal"
        return {"category": category, "urgency": urgency,
                "summary": str(result.get("summary", ""))[:500], "ai_used": True}
    # Deterministic fallback
    hay = f"{state['subject']}\n{state['body']}"
    if SPAM_WORDS.search(hay) or "noreply" in state["from_addr"] or "no-reply" in state["from_addr"]:
        category = "spam"
    elif REPAIR_WORDS.search(hay):
        category = "repair"
    elif RENT_WORDS.search(hay):
        category = "rent"
    else:
        category = "general"
    urgency = "high" if URGENT_WORDS.search(hay) else "normal"
    first_line = next((ln.strip() for ln in state["body"].splitlines() if ln.strip()), state["subject"])
    return {"category": category, "urgency": urgency,
            "summary": first_line[:300], "ai_used": False}


def match(state: EmailState) -> EmailState:
    tenant = Tenant.objects.filter(company_id=state["company_id"],
                                   email__iexact=state["from_addr"]).first()
    return {"tenant_id": tenant.pk if tenant else None}


def draft(state: EmailState) -> EmailState:
    from .models import Mailbox  # local import avoids circulars at module load
    if state["category"] == "spam":
        return {"draft": ""}
    mailbox = Mailbox.objects.filter(company_id=state["company_id"]).first()
    signoff = (mailbox.signature.strip() if mailbox and mailbox.signature else "")
    tenant = Tenant.objects.filter(pk=state["tenant_id"]).first() if state.get("tenant_id") else None
    context = (
        f"Company: {mailbox.company.name if mailbox else 'the letting agent'}\n"
        f"Category: {state['category']}\nUrgency: {state['urgency']}\n"
        f"Summary of their email: {state['summary']}\n"
        f"Tenant name: {tenant.first_name if tenant else 'unknown'}\n"
        f"Sign-off to use: {signoff or 'The team'}"
    )
    if knowledge := knowledge_for(state["company_id"], state["summary"] or state["body"][:1000]):
        context += f"\n\n{knowledge}\nUse these excerpts where they answer the sender's question."
    result = llm.chat_json(prompt_for(state["company_id"], DRAFT_SYSTEM, "reply_instructions"), context)
    if result and result.get("reply"):
        return {"draft": str(result["reply"]).strip()[:4000]}
    # Template fallback
    name = tenant.first_name if tenant else "there"
    if state["category"] == "repair":
        body_text = (f"Hi {name},\n\nThanks for letting us know. We've logged this as a "
                     f"maintenance job and someone will be in touch shortly to arrange access.\n\n")
    elif state["category"] == "rent":
        body_text = (f"Hi {name},\n\nThanks for your message about rent. We've noted it on "
                     f"your file and will come back to you shortly.\n\n")
    else:
        body_text = f"Hi {name},\n\nThanks for your message. We've passed it to the team and will reply properly soon.\n\n"
    return {"draft": body_text + (signoff or "Kind regards")}


def persist(state: EmailState) -> EmailState:
    from .mail import send_reply
    from .models import InboundEmail, Mailbox

    item = InboundEmail.objects.get(pk=state["email_id"])
    item.category = state["category"]
    item.urgency = state["urgency"]
    item.ai_summary = state["summary"]
    item.ai_used = state["ai_used"]
    item.tenant_id = state.get("tenant_id")
    item.draft_reply = state["draft"]

    tenant = Tenant.objects.filter(pk=state["tenant_id"]).first() if state.get("tenant_id") else None
    if tenant is not None:
        Communication.objects.create(
            company=item.company, content_type=ContentType.objects.get_for_model(Tenant),
            object_id=tenant.pk, channel="email", direction="in",
            subject_line=item.subject, summary=item.body[:2000], occurred_at=item.received_at)

    if state["category"] == "repair" and tenant is not None and tenant.property_id:
        # A job needs a property; unmatched repairs stay as inbox drafts only.
        job = Job.objects.create(
            company=item.company,
            property=tenant.property,
            tenant=tenant,
            title=item.subject[:200] or f"Repair reported by {item.from_addr}",
            description=f"Reported by email from {item.from_addr}:\n\n{item.body[:3000]}",
            priority="urgent" if state["urgency"] == "high" else "normal")
        item.job = job

    mailbox = Mailbox.objects.filter(company_id=state["company_id"]).first()
    if state["category"] == "spam":
        item.status = InboundEmail.Status.IGNORED
    elif mailbox and mailbox.mode == Mailbox.Mode.AUTO and state["draft"]:
        try:
            send_reply(mailbox, item.from_addr, item.subject, state["draft"])
            item.status = InboundEmail.Status.SENT
            item.sent_at = timezone.now()
            if tenant is not None:
                Communication.objects.create(
                    company=item.company, content_type=ContentType.objects.get_for_model(Tenant),
                    object_id=tenant.pk, channel="email", direction="out",
                    subject_line=f"Re: {item.subject}", summary=state["draft"][:2000])
        except Exception as e:  # noqa: BLE001
            item.status = InboundEmail.Status.ERROR
            item.error = str(e)[:1000]
    else:
        item.status = InboundEmail.Status.AWAITING
    item.save()
    return state


def build_graph():
    from langgraph.graph import END, StateGraph
    g = StateGraph(EmailState)
    g.add_node("classify", classify)
    g.add_node("match", match)
    g.add_node("draft", draft)
    g.add_node("persist", persist)
    g.set_entry_point("classify")
    g.add_edge("classify", "match")
    g.add_edge("match", "draft")
    g.add_edge("draft", "persist")
    g.add_edge("persist", END)
    return g.compile()


_graph = None


def process_inbound(item):
    """Run the pipeline over one InboundEmail row."""
    global _graph
    if _graph is None:
        _graph = build_graph()
    initial: EmailState = {
        "email_id": item.pk,
        "company_id": item.company_id,
        "subject": item.subject,
        "body": item.body,
        "from_addr": item.from_addr,
    }
    try:
        _graph.invoke(initial)
    except Exception as e:  # noqa: BLE001 - never lose an email because the pipeline broke
        item.status = item.Status.ERROR
        item.error = str(e)[:1000]
        item.save(update_fields=["status", "error"])
    item.refresh_from_db()
    return item
