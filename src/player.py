class Player:
    def __init__(self,mode):
        self.mode = mode
        self.selector = None
        self.mess_list = []
        if mode in ["gpt35", "gpt4","llama2_70b_chat","bloomchat_176b"]:
            self.mess_list.append({"role": "system", "content": "You are a player."})
        self.get_api()
    def add_query(self,query):
        self.mess_list.append({"role": "user", "content": query})
    def add_output(self,output):
        self.mess_list.append({"role": "assistant", "content": output})
    def query_player(self, query, *, force_answer=False):
        self.add_query(query)
        if self.selector and not force_answer:
            out = self.selector.select(self.api_func, self.mess_list)
        else:
            out = self.api_func(self.mess_list)
        self.add_output(out)
        return out
    def get_api(self):
        if self.mode == "gpt4":
            from chat_api.gpt4_api import gpt4_messages
            self.api_func = gpt4_messages
        elif self.mode == "gpt35":
            from chat_api.gpt35_api import gpt35_messages
            self.api_func = gpt35_messages
        elif self.mode == "bloomchat_176b":
            from chat_api.Bloomchat.cli import get_message
            self.api_func = get_message
        elif self.mode == "llama2_70b_chat":
            from chat_api.Llama2_chat.chat_completion import get_message
            self.api_func = get_message


