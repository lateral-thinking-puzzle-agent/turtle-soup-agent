class Host:
    def __init__(self,host_mode = "gpt4"):
        self.mess_list = []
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

