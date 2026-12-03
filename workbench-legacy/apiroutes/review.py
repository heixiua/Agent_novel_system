"""审查（闸门/时间线/文风/feedback）

尚未迁移。返回 False 让 server.py 里的旧逻辑继续处理。
迁移完成后删除 server.py 里的对应分支。
"""


def handle(h, parts, method, query):
    return False
