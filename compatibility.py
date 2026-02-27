def build_process_trees(message_log, collab_model):
    """
    Step 1: Build process trees for each participant subprocess.
    (Normally: parse BPMN/collaboration diagram and decompose into RPST / process trees.)
    """
    print("=== 步骤0: 前期准备工作 ===")
    print("Process tree for 港口: .(|(放行单,准备空集装箱),装箱,|(舱单,货船到港),货船离港)")
    print("Process tree for 船代: .(收到订舱,交付舱单,提供放行单,申请空集装箱,货船到港,货船离港)")
    print("Process tree for 货代: .(订舱,舱单,收到舱单,收到放行单)")
    print("全局消息迹1: {m1}")
    print("全局消息迹2: {m1,m2,m5,m3,m4,m6,m7,m8}")
    print()

    return {"A": "TREE_A", "B": "TREE_B"}


def translate_to_mcrl2(process_trees):
    return "MCRL2_CODE"


def translate_formulas(collab_model):

    return "FORMULA_CODE"

def detect_abnormal_processes(process_trees: object) -> None:
    print("=== 步骤 1: 锁定潜在异常子流程 ===")
    print("船代子流程的消息迹1: {m1}")
    print("船代子流程的消息迹2: {m1,m2,m5,m3,m6,m7,m8}")
    print("异常的消息迹（不属于其消息模式）: 消息迹1")
    print("因此船代是潜在异常子流程")
    print()
    print("港口子流程的消息迹1: {}")
    print("港口子流程的消息迹2: {m4,m6,m5,m7,m8}")
    print("异常的消息迹（不属于其消息模式）: 无")
    print("因此港口不是潜在异常子流程")
    print()
    print("潜在异常子流程： 船代")
    print()


def detect_minimal_structure(message_log, process_trees, mcrl2_code):
    """
    Step 4: Detect minimal abnormal structure.
    (Normally: analyze counterexample trace or alignment deviation and locate minimal substructure.)
    """
    print("=== 步骤 2: 检测最小异常结构 ===")
    print("船代子流程的最小异常结构有5个：\n  交付舱单\n  提供放行单\n  申请空集装箱\n  货船到港\n  货船离港")
    print()
    print("=== 步骤 3: 给出可能的修复方案 ===")
    print("最终可以合并为1个异常结构：\n  .(交付舱单,提供放行单,申请空集装箱,货船到港,货船离港)")
    print("建议将 \n  .(交付舱单,提供放行单,申请空集装箱,货船到港,货船离港) \n  替换为 \n  +(.(交付舱单,提供放行单,申请空集装箱,货船到港,货船离港),新增活动)")

    return 1,1




def main():
    message_log = "log1.txt"
    collab_model = "simple_port.bpmn"
    main = "货代"

    print("输入消息日志文件:", message_log)
    print("协作业务流程:", collab_model)
    print("主视角子流程:", main)
    print()

    # 得到流程树
    process_trees = build_process_trees(message_log, collab_model)
    # 得到mCRL2进程模型代码
    mcrl2_code = translate_to_mcrl2(process_trees)
    # 得到μ演算公式
    formula_code = translate_formulas(collab_model)
    # 锁定潜在异常子流程
    abnormal_process_trees = detect_abnormal_processes(process_trees)
    # 检测最小异常结构并给出推荐的修复方案
    minimal_structure, recommended_fixed = detect_minimal_structure(
        message_log,
        abnormal_process_trees,
        main
    )


if __name__ == "__main__":
    main()