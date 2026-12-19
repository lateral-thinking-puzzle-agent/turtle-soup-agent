"""Original player history with an optional memo on the current message copy."""
class Player:
    def __init__(self, mode):
        self.mode = mode
        self.selector = None
        self.strict_json = False
        self.mess_list = [{'role': 'system', 'content': 'You are a player.'}]
        self.get_api()

    def add_query(self, query):
        self.mess_list.append({'role': 'user', 'content': query})

    def add_output(self, output):
        self.mess_list.append({'role': 'assistant', 'content': output})

    def query_player(self, query, memory_context=None, *, force_answer=False, review=False):
        self.add_query(query)
        history = self.mess_list
        receipt = None
        if memory_context is not None:
            history = [dict(message) for message in history]
            history[-1]['content'] += '\n\n<public_memory_note>\n' + memory_context + '\n</public_memory_note>'
            if not hasattr(self, 'memory_deliveries'):
                self.memory_deliveries = []
            receipt = {'request': len(self.mess_list)//2, 'role': 'user',
                       'history_messages': len(history),
                       'system_messages': sum(m['role'] == 'system' for m in history),
                       'memo_characters': len(memory_context), 'status': 'attempted'}
            self.memory_deliveries.append(receipt)
        if review and force_answer:
            out = self.api_func(history, reasoning_effort='high', request_purpose='final_review')
        elif self.selector and not force_answer:
            if memory_context is None:
                out = self.selector.select(self.api_func, history)
            else:
                out = self.selector.select(self.api_func, self.mess_list, memo=memory_context,
                                           player_history=history)
        else:
            out = self.api_func(history)
        if receipt is not None:
            receipt['status'] = 'returned'
        self.add_output(out)
        return out

    def get_api(self):
        if self.mode == 'gpt4':
            from chat_api.gpt4_api import gpt4_messages
            self.api_func = gpt4_messages
        elif self.mode == 'gpt35':
            from chat_api.gpt35_api import gpt35_messages
            self.api_func = gpt35_messages
        else:
            raise ValueError('Only gpt35 and gpt4 API aliases are retained')
