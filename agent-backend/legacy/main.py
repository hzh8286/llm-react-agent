#导入标准库
import os #调用os.getenv()
import json #字符串和python对象之间转换，把模型返回的一整串字符解析成字典(json.loads),把字典打包成json字符串发送给浏览器(json.dumps)
import time
import ast #导入抽象语法树模块，把一段字符串代码拆解成一棵树状的语法结构,代替eval防止用户恶意输入，只允许数字和加减乘除，拒绝一切函数调用
import operator #把运算符变成函数：1+2变成operate.add(1,2),配合ast使用
import requests #向DeepSeek发送HTTP请求，同步阻塞的库，发请求时当前线程暂停等待
from pathlib import Path #处理文件路径
#导入Web框架
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse #SSE流式输出载体
from fastapi.middleware.cors import CORSMiddleware #跨域中间件
from pydantic import BaseModel #声明请求体必须长这样，FastAPI会自动校验并转换成对象，不合法直接返回422
from dotenv import load_dotenv #从.env文件读取配置函数，把敏感信息放在代码之外
#把.env读进环境变量
load_dotenv(dotenv_path=Path(__file__).parent / ".env") #取绝对路径防止因为目录不通风读不到配置
#创建应用并配置跨域
app = FastAPI(title="ReAct Agent Backend", version="2.0") #创建Web应用实例，title，version显示在127.0.0.1：8001/docs页面上
app.add_middleware( #给应用安装中间件
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], #只这允许两个来源访问接口（白名单）
    allow_methods=["*"], #允许所有HTTP方法：GET.POST.OPTIONS...
    allow_headers=["*"], #允许所有请求头
)
#读取配置构造请求头
BASE_URL = os.getenv("BASE_URL")
API_KEY = os.getenv("API_KEY")
MODEL_NAME = os.getenv("MODEL_NAME")
headers = { #构造HTTP请求头字典
    "Authorization": f"Bearer {API_KEY}", #服务器靠他来识别你是谁
    "Content-Type": "application/json", #告诉服务器我发送的是JSON
}
#系统提示词与星期表
SYSTEM_PROMPT = (
    "你是一个可以调用工具的智能体。"
    "用户问现在几点、今天几号、星期几时，调用 get_current_time。"
    "用户需要做算术、数值计算时，调用 calculator，表达式只能包含数字和 + - * / ** % ( ) 。"
    "拿到工具结果后，用中文直接回答，不要复述工具调用过程。"
)
WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"]
#运算符白名单
OPERATORS = { #建立字典，把语法树中的节点类型映射到真正执行运算的函数
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
}
#定义请求体结构
class ChatRequest(BaseModel): #定义一个类并继承Pydantic的BaseModel，继承后具备自动检验和自动生成接口文档的能力
    messages: list #类的一个属性说明，表示请求里必须有message字段且必须是列表
#时间工具的实现
def get_current_time() -> str:
    now = time.localtime()
    return time.strftime("%Y年%m月%d日 %H:%M:%S", now) + f" 星期{WEEKDAYS[now.tm_wday]}"
#安全求值逻辑
def _eval_node(node):
    if isinstance(node, ast.Expression):
        #isinstance(对象，类型)用来判断类型，Expression是ast.prase返回的最外层节点，里面才是真正的表达式
        return _eval_node(node.body) #剥掉外壳，对自己内部节点继续求值（递归）
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        #如果节点是常量并且值是整型或者浮点型就返回，（这是递归的终点（正常情况））
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
        return OPERATORS[type(node.op)](_eval_node(node.left), _eval_node(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval_node(node.operand)
    raise ValueError("unsupported expression")

#计算器指令
def calculator(expression: str) -> str:
    try:
        result = _eval_node(ast.parse(expression, mode="eval"))
    except Exception:
        return "计算失败，请给出只包含数字与运算符的合法表达式"
    if isinstance(result, float) and result.is_integer():
        result = int(result)
    return str(result)


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_current_time",
            "description": "获取当前的日期、时间与星期",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "计算数学表达式，例如 123*45+6",
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "只包含数字与 + - * / ** % ( ) 的表达式",
                    }
                },
                "required": ["expression"],
            },
        },
    },
]

#工具分发
def run_tool(name, args):
    if name == "get_current_time":
        return get_current_time()
    if name == "calculator":
        return calculator(str(args.get("expression", "")))
    return "未知工具"

#调用模型
def call_model(messages):
    payload = { #载荷，给服务器的数据
        "model": MODEL_NAME,
        "messages": messages,
        "stream": True,
        "tools": TOOLS,
    }
    resp = requests.post(BASE_URL, headers=headers, json=payload, stream=True, timeout=120)
    if resp.status_code != 200:
        raise HTTPException(status_code=resp.status_code, detail=resp.text)
    return resp

#主循环的准备
def stream_agent(messages):     #yield:生成器函数，调用先返回生成器对象，要结果才跑一段
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}] + messages
    #用+把system消息放在对话历史最前面生成新列表防止污染原始数据
    try:
        for _ in range(5):
            resp = call_model(msgs) #把累计完整对话发给模型
            content = ""
            calls = {}
            #读上流游，拆除文字和工具参数
            for line in resp.iter_lines(decode_unicode=True): #逐行读取上流响应，不等全部接受完
                if not line or not line.startswith("data: "):
                    continue
                chunk = line[6:]
                if chunk == "[DONE]":
                    break
                obj = json.loads(chunk) #把截取的字符串解析成Python字典
                delta = obj["choices"][0]["delta"] #列表的链式取值拿到核心增量数据delta
                piece = delta.get("content") #获取文字内容
                if piece:
                    content += piece
                    yield f"data: {json.dumps({'t': piece}, ensure_ascii=False)}\n\n" #yield把数据交出去
                for item in delta.get("tool_calls") or []: #or[]：把None变成空列表，避免对None做迭代报错
                    idx = item.get("index", 0)
                    slot = calls.setdefault(idx, {"id": "", "name": "", "arguments": ""})  #setdefault键存在就返回已有值，不存在就放入默认值返回
                    if item.get("id"):
                        slot["id"] = item["id"]
                    fn = item.get("function") or {}
                    if fn.get("name"):
                        slot["name"] = fn["name"]
                    if fn.get("arguments"):
                        slot["arguments"] += fn["arguments"] #字符串累加，arguments不是一个完整的JSON被切碎了需要一片片拼起来
            #判断要不要执行工具，并把消息拼回去
            if not calls: #没有工具调用结束生成器
                return
            ordered = [calls[i] for i in sorted(calls)] #把字典按index排序后转成列表
            tool_calls_msg = []
            for i, c in enumerate(ordered):
                c["id"] = c["id"] or f"call_{i}" #id为空时使用后面的默认值
                tool_calls_msg.append(
                    {
                        "id": c["id"],
                        "type": "function",
                        "function": {
                            "name": c["name"],
                            "arguments": c["arguments"] or "{}",
                        },
                    }
                )
            msgs.append(
                {
                    "role": "assistant", #协议要求，带tool_calls的信息角色必须是assistant
                    "content": content or None,
                    "tool_calls": tool_calls_msg,
                }
            )
            #执行工具
            for c in ordered: #逐个执行本轮所有工具调用
                try:
                    args = json.loads(c["arguments"] or "{}") #把字符串解析成字典
                except json.JSONDecodeError: #专门捕获json解析错误
                    args = {}
                result = run_tool(c["name"], args)
                yield f"data: {json.dumps({'tool': c['name']}, ensure_ascii=False)}\n\n" #在真正执行前告诉前端调用了什么工具
                msgs.append({"role": "tool", "tool_call_id": c["id"], "content": result})

        yield f"data: {json.dumps({'t': '（工具调用次数过多，已停止）'}, ensure_ascii=False)}\n\n"
    except HTTPException:
        raise
    except Exception as e:
        yield f"data: {json.dumps({'t': f'服务异常：{e}'}, ensure_ascii=False)}\n\n" #发送一条错误文本给前端

#注册接口
@app.post("/chat/stream")  #注册chat_stream为路由，方法是post，路径是/chat/stream
def chat_stream(req: ChatRequest): #参数名：类型，ChatRequest类型FastAPI会自动把请求体的JSON解析成这个对象并检验
    return StreamingResponse(stream_agent(req.messages), media_type="text/event-stream")

#健康检查
@app.get("/health") #注册get路由
def health():
    return {"status": "ok", "model": MODEL_NAME, "tools": [t["function"]["name"] for t in TOOLS]}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8001)
