from datetime import date
from app.conversations.agent import ConversationAgent, is_stop, is_abusive

def test_tamil_address_prompt():
    result=ConversationAgent().start({"reason_code":"ADDRESS_ISSUE","language":"ta"})
    assert result["language"]=="ta" and "முகவரி" in result["messages"][0]

def test_reattempt_requires_confirmation():
    agent=ConversationAgent(); conv=agent.start({"reason_code":"CUSTOMER_NOT_REACHABLE","language":"en"})
    result=agent.reply(conv,"tomorrow morning",today=date(2026,12,27))
    assert result["status"]=="awaiting_confirmation" and result["outcome"]["action"]=="reattempt"
    confirmed=agent.reply(conv,"YES",today=date(2026,12,27))
    assert confirmed["status"]=="confirmed" and confirmed["outcome"]["action"]=="reattempt"

def test_stop_and_abuse():
    assert is_stop("STOP") and is_abusive("you idiot")
