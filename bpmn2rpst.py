import pm4py
import os

if __name__ == "__main__":
    # 获取当前目录下所有的 .bpmn 文件
    bpmn_files = [f for f in os.listdir() if f.endswith(".bpmn")]

    # 遍历所有 .bpmn 文件并处理
    for bpmn_file in bpmn_files:
        print(f"Processing file: {bpmn_file}")
        bpmn = pm4py.read_bpmn(bpmn_file)
        rpst = pm4py.convert_to_process_tree(bpmn)

        rpststr = str(rpst)
        rpststr = rpststr.replace("->", ".")
        rpststr = rpststr.replace("'", "")
        rpststr = rpststr.replace(" ", "")
        rpststr = rpststr.replace("+", "|")
        rpststr = rpststr.replace("X", "+")
        print(f"Processed RPST for {bpmn_file}:")
        print(rpststr)
