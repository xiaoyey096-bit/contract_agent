from app.db import create
from app.graph import turn

if __name__ == "__main__":
    sid = create()
    while True:
        line = input("合同问数（exit 退出）> ")
        if line == "exit":
            break
        result = turn(sid, line)
        print(result["reply"], result["filters"], result["trace"])
        if result["download"]:
            print("http://127.0.0.1:8000" + result["download"])
