import requests

LLM_API_KEY = "sk-4a77e57001fb4e8295d2ef93e2a713e1"
LLM_URL = "https://api.deepseek.com/chat/completions"
payload = {
    "model": "deepseek-chat",
    "messages": [{"role":"user","content":"你好"}]
}
headers = {"Authorization":f"Bearer {LLM_API_KEY}","Content-Type":"application/json"}
try:
    res = requests.post(LLM_URL, json=payload, headers=headers, timeout=15)
    print("状态码：", res.status_code)
    print("返回内容：", res.text)
except Exception as e:
    print("异常：", e)
