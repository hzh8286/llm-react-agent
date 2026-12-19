"""本地启动后端服务（PyCharm 直接运行入口）。

用法：在 PyCharm 打开本文件，点击行号旁的绿色三角运行即可；
等价于终端命令：uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload

注意：早期 Demo 脚本已归档到 legacy/main.py，不要运行；新入口为 app.main:app。
"""
import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=8001,
        reload=True,
    )
