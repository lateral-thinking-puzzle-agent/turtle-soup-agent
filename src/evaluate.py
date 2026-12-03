import re
import os
import json
from statistics import mean

class Eval:
    def __init__(self, mode, host_records,clue,template,host_mode):
        self.mode = mode
        self.host_records = host_records
        self.clue = clue
        self.template = template
        self.host_mode = host_mode
        self.stopset = set()
        self.tokenize = lambda text: re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", text.lower())
        if host_mode == "gpt4":
            from chat_api.gpt4_api import gpt4_request
            self.api_request = gpt4_request
        elif host_mode == "gpt35":
            from chat_api.gpt35_api import gpt35_request
            self.api_request = gpt35_request


    def evaluate(self,item):
        if not self.host_records or len(self.host_records) % 2 != 0:
            item["prompt_question"] = item["prompt_answer"] = item["eval_question"] = item["eval_answer"] = ""
            item["question_score"] = item["answer_score"] = item["diversity"] = 0.0
            item["question_score_is_valid"] = item["answer_score_is_valid"] = True

        else:
            self.turn_num = []
            guessed_answer = self.host_records[-2]["content"]
            question_record, question_all = [], []
            flag = True
            question_pattern = re.compile(r"([Qq]uestion|问题).*?[:：]\s*(.+?[?？])")
            response_pattern = re.compile(r"[Rr]esponse|回答")
            for i in range(0, len(self.host_records), 2):
                if not (self.host_records[i]["role"] == "user" and self.host_records[i + 1]["role"] == "assistant"):
                    flag = False
                    break
                user_content, assistant_content = self.host_records[i]["content"], self.host_records[i + 1]["content"]
                assistant_content = assistant_content.strip()
                question_match = question_pattern.search(user_content)
                response_match = response_pattern.search(assistant_content)
                if question_match is None or response_match is None:
                    continue
                question = question_match.group(2)
                # if "无关" in assistant_content:
                question_all.append(question)
                if re.search(r"无关|[iI]rrelevant", assistant_content) is not None:
                    continue
                question_record.append(question)


            if not flag:
                print("error")
            if len(question_record) <= 0:
                item["prompt_question"] = item["prompt_answer"] = item["eval_question"] = item["eval_answer"] = ""
                item["question_score"] = item["answer_score"] = item["diversity"] = 0.0
                item["question_score_is_valid"] = item["answer_score_is_valid"] = True
            else:
                question_exp = "\n".join(question_record)

                prompt_is_yn = self.template["is_question"].replace("{proposed_question}", question_exp)
                is_yn_out = self.api_request(prompt_is_yn, temperature=0.3, topP=0.7)
                question_record,yn_valid = self.is_yn_filter(is_yn_out, question_record)
                if len(question_record) <= 0 or yn_valid == False:
                    item["prompt_question"] = item["prompt_answer"] = item["eval_question"] = item["eval_answer"] = ""
                    item["question_score"] = item["answer_score"] = item["diversity"] = 0.0
                    item["question_score_is_valid"] = item["answer_score_is_valid"] = True
                    item["prompt_yn"] = prompt_is_yn
                    item["is_yn_out"] = is_yn_out
                    item["yn_valid"] = yn_valid
                    return
                question_exp = "\n".join(question_record)
                self.turn_num.append(len(question_record))
                prompt_question = self.template["prompt_que_eval"].replace("{proposed_question}", question_exp).replace("{clue}", self.clue)
                prompt_answer = self.template["prompt_ans_eval"].replace("{proposed_ans}", guessed_answer).replace("{clue}", self.clue)
                eval_question = self.api_request(prompt_question,temperature = 0.3, topP = 0.7)
                eval_answer = self.api_request(prompt_answer,temperature = 0.3, topP = 0.7)
                item["prompt_question"] = prompt_question
                item["prompt_answer"] = prompt_answer
                item["eval_question"] = eval_question
                item["eval_answer"] = eval_answer
                question_score, question_score_is_valid = self.evaluate_question(eval_question)
                answer_score, answer_score_is_valid = self.evaluate_overall(eval_answer)
                item["question_score"] = question_score
                item["answer_score"] = answer_score
                item["question_score_is_valid"] = question_score_is_valid
                item["answer_score_is_valid"] = answer_score_is_valid
                item["yn_valid"] = yn_valid
                item["prompt_yn"] = prompt_is_yn
                item["is_yn_out"] = is_yn_out
                item["diversity"] = self.evaluate_jac(question_all)
                item["turns_num"] = mean(self.turn_num)

    def evaluate_jac(self,question_all):
        lis_sim = []
        for i in range(0,len(question_all)):
            for j in range(0,i):
                src = set([tok for tok in list(self.tokenize(question_all[i])) if tok not in self.stopset])
                tgt = set([tok for tok in list(self.tokenize(question_all[j])) if tok not in self.stopset])
                nominator = src.intersection(tgt)
                denominator = src.union(tgt)
                if len(denominator) == 0:
                    continue
                similarity = len(nominator) / len(denominator)
                lis_sim.append(1-similarity)
        return (mean(lis_sim) if lis_sim else 0.0)

    def evaluate_question(self,eval_question):
        eval_question = eval_question.lower()
        num_clue = len(self.clue.split("\n"))
        pattern = re.compile(r"(?:directly related to the questions|是否与问题直接相关)[:：]\s*(yes|no)")
        results = pattern.findall(eval_question)
        if len(results) != num_clue:
            return 0, False
        return sum(["yes" in result for result in results]) / num_clue, True
    def evaluate_overall(self,eval_answer):
        eval_answer = eval_answer.lower()
        num_clue = len(self.clue.split("\n"))
        pattern = re.compile(r"(?:related to the answer|是否与答案相关)[:：]\s*(yes|no)")
        results = pattern.findall(eval_answer)
        if len(results) != num_clue:
            return 0, False
        return sum(["yes" in result for result in results]) / num_clue, True
    def is_yn_filter(self,is_yn_out,question_temp):
        is_yn_out = is_yn_out.lower()
        results = re.findall(r"[:：]\s*(yes|no)\b", is_yn_out)
        if len(results) != len(question_temp):
            return [], False
        question_records = [question_temp[inum] for inum in range(0,len(results)) if results[inum]=="yes"]
        return question_records, True





