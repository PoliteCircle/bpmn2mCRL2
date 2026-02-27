import re
from rpst2proc import convert_to_mcrl2

import xml.etree.ElementTree as ET
import pm4py
import os
import shutil
import subprocess


# 注册命名空间，防止写出 ns0, ns1
ET.register_namespace('bpmn', 'http://www.omg.org/spec/BPMN/20100524/MODEL')
ET.register_namespace('bpmndi', 'http://www.omg.org/spec/BPMN/20100524/DI')
ET.register_namespace('dc', 'http://www.omg.org/spec/DD/20100524/DC')
ET.register_namespace('di', 'http://www.omg.org/spec/DD/20100524/DI')
ET.register_namespace('camunda', 'http://camunda.org/schema/1.0/bpmn')
ET.register_namespace('modeler', 'http://camunda.org/schema/modeler/1.0')

def generate_proc_from_rpst(name, rpst_str):
    # 这是你已有的 RPST 转 proc 的函数模拟实现
    mcrl2_code = convert_to_mcrl2(name, rpst_str)
    return f"{mcrl2_code}"

def parse_input(input_text):
    lines = input_text.strip().splitlines()
    message_flows = []
    rpsts = []

    for line in lines:
        line = line.strip()
        if line.startswith("Message Flow"):
            match = re.match(r"Message Flow from (\w+) to (\w+)", line)
            if match:
                source, target = match.groups()
                message_flows.append((source, target))
        elif line.startswith("RPST for"):
            match = re.match(r"RPST for (\w+):\s*(.*)", line)
            if match:
                name, rpst_expr = match.groups()
                rpsts.append((name, rpst_expr.strip()))
    # print("message_flows = ")
    # print(message_flows)
    # print(rpsts)
    return message_flows, rpsts

def generate_mcrl2(input_text):
    message_flows, rpsts = parse_input(input_text)
    # print("input_text:\n")
    # print(input_text)

    # 创建两个列表来保存 act 和 proc 部分
    act_list = []
    proc_list = []
    init_list = []
    allow_list = []
    # comm_list = []

    # 使用正则表达式来匹配 act 部分
    for name, rpst_str in rpsts:
        mcrl2code = generate_proc_from_rpst(name, rpst_str)
        act_pattern = re.compile(r"act ([\w, ]+);")
        act_match = act_pattern.search(mcrl2code)
        if act_match:
            acts = act_match.group(1).split(',')
            for act in acts:
                act_list.append(act.strip())   # 去除多余的空格
                allow_list.append(act.strip())

        # 使用正则表达式来匹配 proc 部分
        proc_pattern = re.compile(r"proc (\w+) = (.*?);")
        proc_match = proc_pattern.search(mcrl2code)
        proc_list.append(proc_match.group(1) + " = " + proc_match.group(2) + ";")

        # 使用正则表达式来匹配 init 部分
        init_pattern = re.compile(r"init ([\w, ]+);")
        init_match = init_pattern.search(mcrl2code)
        init_list.append(init_match.group(1))

    # Message flow procs
    for source, target in message_flows:
        flow_name = f"MF_{source}_{target}"
        init_list.append(flow_name)
        flow_in = f"i_{source}_{target}"
        comm_in = f"{source} | i_{source}_{target}"
        flow_out = f"o_{source}_{target}"
        comm_out = f"o_{source}_{target} | {target}"
        allow_list.remove(source)
        allow_list.remove(target)
        act_list.append(flow_in)
        act_list.append(flow_out)
        # comm_list.append(comm_in)
        # comm_list.append(comm_out)
        allow_list.append(comm_in)
        allow_list.append(comm_out)
        proc_list.append(f"{flow_name} = {flow_in} . {flow_out};")

    # init expression

    # print(act_list)
    # print(proc_list)
    # print(init_list)
    return "act " + ", ".join(act_list) + ";\n" \
        + "proc\n\t" + "\n\t".join(proc_list) \
        + "\ninit\n\t" \
        + "allow(\n\t\t{" + ", ".join(allow_list) + "},\n\t\t" \
        + " || ".join(init_list) \
        + "\n\t);"

##########################################
##########################################
##########################################
# bpmnco2bpmns的代码

def parse_bpmn(input_file):
    with open(input_file, 'r') as file:
        content = file.read()
    # print(content)
    pattern = r'(<\s*(bpmn:messageFlow|bpmn:sequenceFlow)[^>]*constraint:declarative="[^"]*"[^>]*\s*/>)'
    # pattern = r'(bpmn:messageFlow|bpmn:sequenceFlow)'
    # 使用正则表达式查找所有符合条件的元素
    removed_elements = re.findall(pattern, content)

    # 删除这些元素
    modified_xml = re.sub(pattern, '', content)
    # print("removed_elements=")
    # for element in removed_elements:
        # print(element)
    # print("-------")
    # print(modified_xml)

    # return modified_xml, removed_elements

    # 从删除的flow元素中提取id
    removed_ids = [re.search(r'id="([^"]*)"', element[0]).group(1) for element in removed_elements]

    # print("removedids")
    # print(removed_ids)
    # 处理incoming和outgoing信息
    for flow_id in removed_ids:
        # 删除所有任务中的incoming或outgoing为flow_id的连接
        # 使用 flow_id 创建正则表达式匹配要删除的 <bpmn:incoming>元素
        pattern = rf'<bpmn:incoming>{flow_id}</bpmn:incoming>'
        # 删除匹配的部分
        modified_xml = re.sub(pattern, '', modified_xml)

        # 使用 flow_id 创建正则表达式匹配要删除的 <bpmn:outgoing>元素
        pattern = rf'<bpmn:outgoing>{flow_id}</bpmn:outgoing>'
        # 删除匹配的部分
        modified_xml = re.sub(pattern, '', modified_xml)

    # print("-------modified_xml")
    # print(modified_xml)
    tree = ET.ElementTree(ET.fromstring(modified_xml))
    root = tree.getroot()

    # 获取 collaboration 和其他信息
    collaboration = root.find('{http://www.omg.org/spec/BPMN/20100524/MODEL}collaboration')
    participants = collaboration.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}participant')
    message_flows = collaboration.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}messageFlow')

    processes = root.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}process')
    bpmndi = root.findall('{http://www.omg.org/spec/BPMN/20100524/DI}BPMNDiagram')

    # 查找包含 constraint:declarative 属性的元素
    constraints = []

    # print(constraints)

    for element in removed_elements:
        # 获取 sourceRef 和 targetRef
        source_ref = re.search(r'sourceRef="([^"]*)"', element[0])
        target_ref = re.search(r'targetRef="([^"]*)"', element[0])

        if source_ref and target_ref:
            source_ref_value = source_ref.group(1)
            target_ref_value = target_ref.group(1)

            # 根据 sourceRef 和 targetRef 获取对应的元素
            source_element = root.find(f".//*[@id='{source_ref_value}']")
            target_element = root.find(f".//*[@id='{target_ref_value}']")

            # 获取 name 属性
            source_name = source_element.attrib.get('name', 'Unnamed') if source_element is not None else 'Unnamed'
            target_name = target_element.attrib.get('name', 'Unnamed') if target_element is not None else 'Unnamed'
            # print(element)
            type = re.search(r'constraint:declarative="([^"]*)"', element[0]).group(1)
            # 将 source_name 和 target_name 组成的 tuple 添加到 constraints 列表
            constraints.append((source_name, target_name, type))
    #
    # print("constraints:")
    # print(constraints)

    return collaboration, participants, message_flows, processes, bpmndi, constraints, modified_xml


def extract_process_by_id(processes, process_id):
    for process in processes:
        if process.attrib['id'] == process_id:
            return process
    return None


def generate_bpmn_for_process(collaboration, process, bpmndi, output_file):
    # 创建新的 definitions 元素
    bpmn = ET.Element('{http://www.omg.org/spec/BPMN/20100524/MODEL}definitions', {
        'xmlns:modeler': 'http://camunda.org/schema/modeler/1.0',
        'targetNamespace': 'http://bpmn.io/schema/bpmn'
    })

    # 创建新的 collaboration， 只包含当前流程的 participant 和 message flow
    new_collaboration = ET.Element('{http://www.omg.org/spec/BPMN/20100524/MODEL}collaboration', {
        'id': f'Collaboration_{process.attrib["id"]}'
    })

    # 只保留当前流程相关的 participant 和 message flow
    for participant in collaboration.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}participant'):
        if participant.attrib.get('processRef') == process.attrib['id']:
            new_collaboration.append(participant)

    # 根据当前流程，筛选与之相关的 message flow
    for flow in collaboration.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}messageFlow'):
        if flow.attrib.get('sourceRef') == process.attrib['id'] or flow.attrib.get('targetRef') == process.attrib['id']:
            new_collaboration.append(flow)

    # Append the new collaboration to the BPMN root element
    bpmn.append(new_collaboration)

    # Append the process itself
    bpmn.append(process)

    # Append BPMN diagram (bpmndi)
    for diagram in bpmndi:
        bpmn.append(diagram)

    # Write to the output file
    tree = ET.ElementTree(bpmn)
    tree.write(output_file, encoding="UTF-8", xml_declaration=True)


def output_message_flows(message_flows, processes):
    result = ""
    for flow in message_flows:
        source_ref = flow.attrib.get('sourceRef')
        target_ref = flow.attrib.get('targetRef')

        # 获取源和目标活动的 name，而不是 id
        source_name = None
        target_name = None
        for process in processes:
            for activity in process:
                if activity.attrib.get('id') == source_ref:
                    source_name = activity.attrib.get('name')
                if activity.attrib.get('id') == target_ref:
                    target_name = activity.attrib.get('name')

        # 输出活动的名称
        # print(f"Message Flow from {source_name} to {target_name}")
        result += f"Message Flow from {source_name} to {target_name}\n"
    return result

# 写mcrl2工程文件
def create_folder_and_file(spec_file_content, mcrl2constraints):
    # 完整路径
    folder_path = os.path.join("D://", "bpmn2mcrl2project")
    spec_file_path = os.path.join(folder_path, "bpmn2mcrl2project_spec.mcrl2")
    proj_file_path = os.path.join(folder_path, "bpmn2mcrl2project.mcrl2proj")

    # 如果文件夹已存在，先删除它
    if os.path.exists(folder_path):
        shutil.rmtree(folder_path)

    # 重新创建文件夹
    os.makedirs(folder_path)

    # 在文件夹中创建文件，并写入内容
    with open(spec_file_path, 'w') as f:
        f.write(spec_file_content)

    with open(proj_file_path, 'w') as f:
        f.write("<root>\n" +
               f" <spec>bpmn2mcrl2project_spec.mcrl2</spec>\n" +
                " <jittyc>false</jittyc>\n" +
                " <linearisation_method>regular</linearisation_method>\n" +
                "</root>")

    properties_path = os.path.join("D://", "bpmn2mcrl2project//properties")
    os.makedirs(properties_path)
    for mcrl2constraint in mcrl2constraints:
        mcrl2constraint_file_path = os.path.join(properties_path, f"{mcrl2constraint[0]}.mcf")
        with open(mcrl2constraint_file_path, 'w') as f:
            f.write(f"{mcrl2constraint[1]}")


    # print(f"文件夹 {folder_path} 和文件 {file_path} 已创建并写入内容")

# 把constraint约束转化为mcrl2的约束也就是逻辑公式（hennessy-milner逻辑或mu-calculas）
def constraint2mucalculas(constraints):
    mucalculas = []
    print("\nmcrl2的公式：")
    for constraint in constraints:
        if constraint[2] == "response":
            print(f"[true*.{constraint[0]}](mu X.[!{constraint[1]}]X && <true>true)")
            calcu = []
            calcu.append(f"{constraint[0]}_{constraint[1]}_{constraint[2]}")
            calcu.append(f"[true*.{constraint[0]}](mu X.[!{constraint[1]}]X && <true>true)")
            mucalculas.append(calcu)

    return mucalculas

if __name__ == "__main__":
    input_file = 'D:\\bpmnco.bpmn'  # Input file location
    collaboration, participants, message_flows, processes, bpmndi, constraints, modified_xml = parse_bpmn(input_file)

    # 输出消息流的活动名称而不是 id
    input_text = output_message_flows(message_flows, processes)

    # Generate BPMN for each process
    for participant in participants:
        process_id = participant.attrib['processRef']
        process = extract_process_by_id(processes, process_id)

        if process is not None:
            # 获取 collaboration 中 participant 的 name 属性来生成文件名
            participant_name = None
            for participant in collaboration.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}participant'):
                if participant.attrib.get('processRef') == process.attrib['id']:
                    participant_name = participant.attrib.get('name', 'default_name')

            # 如果找不到 participant 的 name，使用默认名称
            if participant_name is None:
                participant_name = 'default_name'

            output_file = f"{participant_name}.bpmn"
            generate_bpmn_for_process(collaboration, process, bpmndi, output_file)
            # print(f"Generated {output_file}")

    # 获取当前目录下所有的 .bpmn 文件
    bpmn_files = [f for f in os.listdir() if f.endswith(".bpmn")]

    # 遍历所有 .bpmn 文件并处理
    for bpmn_file in bpmn_files:
        # print(f"Processing file: {bpmn_file}")
        bpmn = pm4py.read_bpmn(bpmn_file)
        # print("________________________________________"
        #       "\n"
        #       "bpmnfile=")
        rpst = pm4py.convert_to_process_tree(bpmn)

        rpststr = str(rpst)
        rpststr = rpststr.replace("->", ".")
        rpststr = rpststr.replace("'", "")
        rpststr = rpststr.replace(" ", "")
        rpststr = rpststr.replace("+", "|")
        rpststr = rpststr.replace("X", "+")
        filename = os.path.splitext(bpmn_file)[0]
        # print(f"RPST for {filename}: {rpststr}")
        input_text += f"RPST for {filename}: {rpststr}\n"
        # print(rpststr)


    # input_text = """
    # Message Flow from A2 to B2
    # Message Flow from B4 to A4
    # Message Flow from A5 to B6
    # RPST for PA: .(A1,A2,+(A4,A3),A5)
    # RPST for PB: .(B1,B2,B3,|(B4,.(B5,+(B6,B7))))
    # """
    # print("-------------------------------------------")
    # print("----------------转换的中间状态----------------")
    # print("-------------------------------------------")
    # print(input_text)
    # for source, target, type in constraints:
    #     print(f"Constraint : from {source} to {target} type:{type}")
    # mcrl2code = generate_mcrl2(input_text)
    # print("-------------------------------------------")
    # print("-----------------mCRL2文件------------------")
    # print("-------------------------------------------")
    # print(mcrl2code)
    # mcrl2constraint = constraint2mucalculas(constraints)

    # create_folder_and_file(mcrl2code, mcrl2constraint)

    # # 运行terminal命令检验逻辑公式
    # subprocess.run(["mcrl22lps",
    #                 "-v",
    #                 "D:\\bpmn2mcrl2project\\bpmn2mcrl2project_spec.mcrl2",
    #                 "D:\\bpmn2mcrl2project\\bpmn2mcrl2project_spec.lps"])
    # print("\n")
    # subprocess.run(["lps2pbes",
    #                 "-v",
    #                 "D:\\bpmn2mcrl2project\\bpmn2mcrl2project_spec.lps",
    #                 "-f",
    #                 "D:\\bpmn2mcrl2project\\properties\\A1_B4_response.mcf",
    #                 "D:\\bpmn2mcrl2project\\bpmn2mcrl2project_spec.pbes",
    #                 "-c"
    #                 ])
    # print("\n")
    # trueoffalse = subprocess.run(["pbes2bool",
    #                 "D:\\bpmn2mcrl2project\\bpmn2mcrl2project_spec.pbes",
    #                 "-f",
    #                 "D:\\bpmn2mcrl2project\\bpmn2mcrl2project_spec.lps"
    #                 ],
    #                 capture_output = True,
    #                 text = True)
    # # if trueoffalse.stdout[0] == 't':
    # #     trueoffalse = "true"
    # # else:
    # #     trueoffalse = "false"
    # trueoffalse = trueoffalse.stdout.rstrip('\n')
    # print(trueoffalse)
    # print("\n")
    # subprocess.run(["lps2lts",
    #                 "D:\\bpmn2mcrl2project\\bpmn2mcrl2project_spec.pbes.evidence.lps",
    #                 "D:\\bpmn2mcrl2project\\bpmn2mcrl2project_spec.pbes.evidence.lts"
    #                 ])
    # print("\n")
    # # with open("D:\\bpmn2mcrl2project\\result.txt", "a") as f:
    # counterexample = subprocess.run(
    #     ["ltsinfo", "D:\\bpmn2mcrl2project\\bpmn2mcrl2project_spec.pbes.evidence.lts", "-a"],
    #     capture_output=True,  # 关键，捕获 stdout 和 stderr
    #     text=True
    # )
    #
    # # 只关注 stderr
    # counterexample = counterexample.stderr.strip()  # 去掉末尾换行符等空白
    # print(counterexample)
    # # 分行处理
    # lines = counterexample.strip().splitlines()
    #
    # # 找到"关键行"的位置（用strip防止空格问题）
    # idx = None
    # for i, line in enumerate(lines):
    #     if line.strip() == "The action labels of this transition system:":
    #         idx = i + 1
    #         break
    #
    # if idx is None:
    #     print("没找到关键行")
    #     action_labels = []
    # else:
    #     action_labels = lines[idx:]
    #
    # # 处理成想要的格式
    # result = []
    # for label in action_labels:
    #     label = label.strip()
    #     if not label or label == "tau":
    #         continue
    #     if "|" in label:
    #         label = label.split("|")[0]
    #     result.append(label)
    #
    # print(result)

