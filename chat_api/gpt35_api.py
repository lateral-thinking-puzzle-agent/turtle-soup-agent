"""Compatibility names for the original LatEval gpt35 backend."""
from chat_api.compatible import messages, request


def gpt35_messages(mess_list=None, temperature=0.9, top_p=0.95, *, reasoning_effort=None,
                   response_format=None, max_tokens=None, request_purpose='dialogue'):
    return messages(mess_list, temperature, top_p, alias="gpt35",reasoning_effort=reasoning_effort,
                    response_format=response_format,max_tokens=max_tokens,request_purpose=request_purpose)


def gpt35_request(query, temperature=0.3, topP=0.7, top_p=None):
    return request(query, temperature, topP, top_p, alias="gpt35")


hangyan_gpt_messages = gpt35_messages
