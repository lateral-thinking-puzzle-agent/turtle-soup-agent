"""Compatibility names for the original LatEval gpt4 backend."""
from chat_api.compatible import messages, request


def gpt4_messages(mess_list=None, temperature=0.9, top_p=0.95):
    return messages(mess_list, temperature, top_p, alias="gpt4")


def gpt4_request(query, temperature=0.3, topP=0.7, top_p=None):
    return request(query, temperature, topP, top_p, alias="gpt4")


hangyan_gpt_messages = gpt4_messages
