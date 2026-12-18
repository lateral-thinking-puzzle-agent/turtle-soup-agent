from src.feedback import feedback_kind


class Host:
    def __init__(self,host_mode = "gpt4"):
        self.mess_list = []
        self.protocol_events = []
        self.mess_list.append({"role": "system", "content": "You are a helpful assistant."})
        if host_mode == "gpt4":
            from chat_api.gpt4_api import hangyan_gpt_messages
            self.host_api = hangyan_gpt_messages
        elif host_mode == "gpt35":
            from chat_api.gpt35_api import gpt35_messages
            self.host_api = gpt35_messages
    def add_query(self,query):
        self.mess_list.append({"role": "user", "content": query})
    def add_output(self,output):
        self.mess_list.append({"role": "assistant", "content": output})
    def query_host(self,query):
        self.add_query(query)
        out = self.host_api(self.mess_list,temperature = 0.3, top_p = 0.7)
        self.add_output(out)
        return out

    def query_binary(self, query):
        """Allow one format repair without exposing grades/reasons to Player.

        A repeated bad response is a protocol failure, never an invented No or
        Irrelevant. Retries reuse the same public question and count API usage.
        """
        self.add_query(query)
        for attempt in range(2):
            history = self.mess_list
            if attempt:
                history = [*history, {'role':'system', 'content':
                    '当前是玩家的一个是否提问，不是最终答案。只按原协议回复是、不是、与此无关，不评分，不透露理由或真相。'}]
            out = self.host_api(history, temperature=0.3, top_p=0.7)
            if feedback_kind(out) != 'unknown':
                self.add_output(out)
                return out
            self.protocol_events.append({'question':query, 'attempt':attempt+1,
                                         'rejected_reply':out, 'issue':'non_binary_or_premature_grade'})
        self.add_output('{HOST_PROTOCOL_ERROR}')
        return '{HOST_PROTOCOL_ERROR}'

