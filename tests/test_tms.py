import pytest
from app.tms_client import DelliveryTMSClient, TMSConfig

def test_idempotency_key_stable():
    a=DelliveryTMSClient.make_idempotency_key("AWB1","reattempt","conversation-1:reattempt")
    b=DelliveryTMSClient.make_idempotency_key("AWB1","reattempt","conversation-1:reattempt")
    assert a==b

def test_idempotency_key_varies_by_action():
    a=DelliveryTMSClient.make_idempotency_key("AWB1","reattempt","conversation-1")
    b=DelliveryTMSClient.make_idempotency_key("AWB1","address","conversation-1")
    assert a!=b

def test_api_key_required():
    with pytest.raises(ValueError): DelliveryTMSClient(TMSConfig(api_key=""))
