import re
from rpst2proc import convert_to_mcrl2

import xml.etree.ElementTree as ET
import pm4py
import os
import shutil
import subprocess
from pathlib import Path
import shutil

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
        # 若流程清洗后 activity 已不存在，则跳过该 message flow
        if source not in act_list or target not in act_list:
            continue
        flow_name = f"MF_{source}_{target}"
        init_list.append(flow_name)
        flow_in = f"i_{source}_{target}"
        comm_in = f"{source} | i_{source}_{target}"
        flow_out = f"o_{source}_{target}"
        comm_out = f"o_{source}_{target} | {target}"
        if source in allow_list:
            allow_list.remove(source)

        if target in allow_list:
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


############# 转换bpmn使得可以继续pm4py
BPMN_NS = "http://www.omg.org/spec/BPMN/20100524/MODEL"
BPMNDI_NS = "http://www.omg.org/spec/BPMN/20100524/DI"
DC_NS = "http://www.omg.org/spec/DD/20100524/DC"
DI_NS = "http://www.omg.org/spec/DD/20100524/DI"

def _qn(local: str) -> str:
    return f"{{{BPMN_NS}}}{local}"

def _qndi(local: str) -> str:
    return f"{{{BPMNDI_NS}}}{local}"

def _qndc(local: str) -> str:
    return f"{{{DC_NS}}}{local}"

def _qdi(local: str) -> str:
    return f"{{{DI_NS}}}{local}"

def _is_event(elem: ET.Element) -> bool:
    # startEvent/endEvent/intermediate... 都以 Event 结尾
    return elem.tag.startswith(f"{{{BPMN_NS}}}") and elem.tag.endswith("Event")

def _is_start_event(elem: ET.Element) -> bool:
    return elem.tag == _qn("startEvent")

def _is_end_event(elem: ET.Element) -> bool:
    return elem.tag == _qn("endEvent")

def _remove_event_definition_children(elem: ET.Element) -> None:
    for child in list(elem):
        if child.tag.endswith("EventDefinition"):
            elem.remove(child)

def _convert_event_to_task_inplace(elem: ET.Element) -> None:
    # 保留 id/name，只改 tag 和删掉 EventDefinition
    elem.tag = _qn("task")
    _remove_event_definition_children(elem)
    # 可选：删掉 event 特有属性（更稳）
    for k in ["parallelMultiple", "isInterrupting", "cancelActivity", "attachedToRef"]:
        if k in elem.attrib:
            del elem.attrib[k]

def _sanitize_name(s: str) -> str:
    return (s or "").replace(" ", "_")

def _collect_all_bpmn_ids(root: ET.Element) -> set[str]:
    ids: set[str] = set()
    for e in root.iter():
        eid = e.attrib.get("id")
        if eid:
            ids.add(eid)
    return ids

def _prune_orphan_di(root: ET.Element) -> None:
    """保留 BPMNDI，但删除 bpmnElement 指向不存在 id 的 Shape/Edge，避免 modeler 警告。"""
    alive = _collect_all_bpmn_ids(root)
    for diagram in root.findall(_qndi("BPMNDiagram")):
        plane = diagram.find(_qndi("BPMNPlane"))
        if plane is None:
            continue

        for shp in list(plane.findall(_qndi("BPMNShape"))):
            be = shp.attrib.get("bpmnElement")
            if be and be not in alive:
                plane.remove(shp)

        for ed in list(plane.findall(_qndi("BPMNEdge"))):
            be = ed.attrib.get("bpmnElement")
            if be and be not in alive:
                plane.remove(ed)

def preprocess_collaboration_bpmn(
    input_bpmn: Path,
    output_bpmn: Path,
) -> Path:
    """
    在 parse_bpmn 之前做一次“全协作图”的预处理：
    1) 删除所有带 constraint:declarative 的 messageFlow/sequenceFlow（以及相关 incoming/outgoing 引用）
    2) 把所有 eventBasedGateway 改成 exclusiveGateway
    3) 把所有非 start/end 的 Event 改成 Task（name/id 保持）
    4) 规范 name（空格->下划线）
    5) 清理悬空 DI（保留 di 元素，但删除引用不存在 bpmnElement 的 shape/edge）
    """
    tree = ET.parse(str(input_bpmn))
    root = tree.getroot()

    # --- 1) 删除 declarative flow：遍历所有 process/collaboration 下的 sequenceFlow/messageFlow ---
    removed_flow_ids: set[str] = set()

    # process 内的 sequenceFlow
    for proc in root.findall(_qn("process")):
        for sf in list(proc.findall(_qn("sequenceFlow"))):
            # 注意：constraint:declarative 可能带前缀 constraint 或其他
            # 用 attrib 里包含 "declarative" 关键字的键来判断更稳
            has_decl = any(("declarative" in k and "constraint" in k) for k in sf.attrib.keys())
            if has_decl:
                fid = sf.attrib.get("id")
                if fid:
                    removed_flow_ids.add(fid)
                proc.remove(sf)

    # collaboration 内的 messageFlow
    # collab = root.find(_qn("collaboration"))
    # if collab is not None:
    #     for mf in list(collab.findall(_qn("messageFlow"))):
    #         has_decl = any(("declarative" in k and "constraint" in k) for k in mf.attrib.keys())
    #         if has_decl:
    #             fid = mf.attrib.get("id")
    #             if fid:
    #                 removed_flow_ids.add(fid)
    #             collab.remove(mf)

    # 清理 incoming/outgoing 引用（所有 process 内所有元素）
    if removed_flow_ids:
        for proc in root.findall(_qn("process")):
            for node in list(proc):
                for inc in list(node.findall(_qn("incoming"))):
                    if (inc.text or "").strip() in removed_flow_ids:
                        node.remove(inc)
                for out in list(node.findall(_qn("outgoing"))):
                    if (out.text or "").strip() in removed_flow_ids:
                        node.remove(out)

    # --- 2) eventBasedGateway -> exclusiveGateway；3) Event -> Task（保留 start/end） ---
    for proc in root.findall(_qn("process")):
        for elem in list(proc):
            # 网关替换
            if elem.tag == _qn("eventBasedGateway"):
                elem.tag = _qn("exclusiveGateway")

            # 事件替换（跳过 start/end）
            if _is_event(elem):
                if _is_start_event(elem) or _is_end_event(elem):
                    # start/end 的 name 也可以规范一下（可选）
                    if "name" in elem.attrib:
                        elem.attrib["name"] = _sanitize_name(elem.attrib.get("name", ""))
                    continue
                old_name = elem.attrib.get("name", "")
                _convert_event_to_task_inplace(elem)
                if old_name:
                    elem.attrib["name"] = _sanitize_name(old_name)
            else:
                # 普通节点：规范 name
                if "name" in elem.attrib:
                    elem.attrib["name"] = _sanitize_name(elem.attrib.get("name", ""))

    # --- 4) 清理悬空 DI（非常关键：避免 modeler 对 DI 的报警） ---
    _prune_orphan_di(root)

    output_bpmn.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(output_bpmn), encoding="UTF-8", xml_declaration=True)
    return output_bpmn
############# 转换bpmn使得可以继续pm4py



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


def choose_case_and_bpmn() -> tuple[Path, Path]:
    """
    在当前目录下的 experiments 文件夹中选择案例
    返回 (case_dir, collaboration.bpmn 路径)
    """
    base_dir = Path(__file__).resolve().parent
    exp_root = base_dir / "experiments"

    if not exp_root.exists():
        raise FileNotFoundError(f"experiments 目录不存在: {exp_root}")

    cases = sorted([p for p in exp_root.iterdir() if p.is_dir()], key=lambda p: p.name.lower())
    if not cases:
        raise RuntimeError("experiments 目录下没有实验案例文件夹")

    print("\n可用实验案例：")
    for i, c in enumerate(cases, 1):
        print(f"{i}. {c.name}")

    while True:
        try:
            idx = int(input("请选择案例编号: "))
            if 1 <= idx <= len(cases):
                case_dir = cases[idx - 1]
                break
        except:
            pass
        print("输入无效，请重新输入")

    bpmn_file = case_dir / "collaboration.bpmn"
    if not bpmn_file.exists():
        raise FileNotFoundError(f"未找到 {bpmn_file}")

    return case_dir, bpmn_file

def write_properties(case_dir: Path, mcrl2constraints: list[list[str]]) -> Path:
    """
    把 mcrl2constraints 写到 experiments/xxx/properties 下
    返回 properties_dir
    """
    properties_dir = case_dir / "properties"
    properties_dir.mkdir(parents=True, exist_ok=True)

    # 每次运行先删除旧的 .mcf（避免混在一起）
    for old in properties_dir.glob("*.mcf"):
        old.unlink()

    for name, formula in mcrl2constraints:
        (properties_dir / f"{name}.mcf").write_text(formula, encoding="utf-8")

    return properties_dir

def choose_property_file(properties_dir: Path) -> Path:
    mcf_files = sorted(list(properties_dir.glob("*.mcf")), key=lambda p: p.name.lower())
    if not mcf_files:
        raise RuntimeError(f"{properties_dir} 下没有生成任何 .mcf 文件")

    print("\n可验证的性质（.mcf）：")
    for i, p in enumerate(mcf_files, 1):
        print(f"{i}. {p.name}")

    while True:
        try:
            idx = int(input("请选择要验证的性质编号: "))
            if 1 <= idx <= len(mcf_files):
                return mcf_files[idx - 1]
        except:
            pass
        print("输入无效，请重新输入")

def create_folder_and_file(project_dir: Path, spec_file_content: str):
    """
    创建/重建 mcrl2 工程目录，并写入 spec + proj
    """
    if project_dir.exists():
        shutil.rmtree(project_dir)
    project_dir.mkdir(parents=True, exist_ok=True)

    spec_file_path = project_dir / "bpmn2mcrl2project_spec.mcrl2"
    proj_file_path = project_dir / "bpmn2mcrl2project.mcrl2proj"

    spec_file_path.write_text(spec_file_content, encoding="utf-8")
    proj_file_path.write_text(
        "<root>\n"
        " <spec>bpmn2mcrl2project_spec.mcrl2</spec>\n"
        " <jittyc>false</jittyc>\n"
        " <linearisation_method>regular</linearisation_method>\n"
        "</root>",
        encoding="utf-8"
    )

    return spec_file_path, proj_file_path

if __name__ == "__main__":
    case_dir, input_file = choose_case_and_bpmn()
    print("使用 BPMN:", input_file)

    # 1) tmp 目录：每次先删再建
    tmp_dir = case_dir / "tmp"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    # 2) 在解析前先预处理协作 BPMN（保留 DI，消除 modeler 报警）
    # pre_bpmn = case_dir / "tmp" / "collaboration.preprocessed.bpmn"
    # preprocess_collaboration_bpmn(input_file, pre_bpmn)
    # 3) 解析协作 BPMN
    collaboration, participants, message_flows, processes, bpmndi, constraints, modified_xml = parse_bpmn(
        str(input_file))

    # 输出消息流
    input_text = output_message_flows(message_flows, processes)

    # 4) 拆分并生成单流程 BPMN 到 tmp_dir
    for participant in participants:
        process_id = participant.attrib['processRef']
        process = extract_process_by_id(processes, process_id)

        if process is not None:
            participant_name = None
            for p in collaboration.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}participant'):
                if p.attrib.get('processRef') == process.attrib['id']:
                    participant_name = p.attrib.get('name', 'default_name')

            if participant_name is None:
                participant_name = 'default_name'

            output_file = tmp_dir / f"{participant_name}.bpmn"
            generate_bpmn_for_process(collaboration, process, bpmndi, str(output_file))
            # 新增：事件->task 的后处理
            # postprocess_single_bpmn_events(output_file)

    # 5) 只处理 tmp_dir 下的 .bpmn
    bpmn_files = sorted([p for p in tmp_dir.iterdir() if p.suffix.lower() == ".bpmn"], key=lambda p: p.name.lower())

    for bpmn_path in bpmn_files:
        bpmn = pm4py.read_bpmn(str(bpmn_path))
        print("bpmn file:"+str(bpmn_path))
        rpst = pm4py.convert_to_process_tree(bpmn)

        rpststr = str(rpst)
        rpststr = rpststr.replace("->", ".")
        rpststr = rpststr.replace("'", "")
        rpststr = rpststr.replace(" ", "")
        rpststr = rpststr.replace("+", "|")
        rpststr = rpststr.replace("X", "+")
        filename = bpmn_path.stem

        input_text += f"RPST for {filename}: {rpststr}\n"


    # input_text = """
    # Message Flow from A2 to B2
    # Message Flow from B4 to A4
    # Message Flow from A5 to B6
    # RPST for PA: .(A1,A2,+(A4,A3),A5)
    # RPST for PB: .(B1,B2,B3,|(B4,.(B5,+(B6,B7))))
    # """
    print("-------------------------------------------")
    print("----------------转换的中间状态----------------")
    print("-------------------------------------------")
    print(input_text)
    for source, target, type in constraints:
        print(f"Constraint : from {source} to {target} type:{type}")
    mcrl2code = generate_mcrl2(input_text)
    print("-------------------------------------------")
    print("-----------------mCRL2文件------------------")
    print("-------------------------------------------")
    print(mcrl2code)

    mcrl2constraint = constraint2mucalculas(constraints)
    print(mcrl2constraint)

    # 1) 写 properties 到 experiments/xxx/properties
    properties_dir = write_properties(case_dir, mcrl2constraint)

    # 2) 让用户选择要验证哪个性质
    chosen_mcf = choose_property_file(properties_dir)
    print("选择验证性质:", chosen_mcf)

    # 3) 创建 mcrl2 工程到 experiments/xxx/tmp_mcrl2project（每次先删旧）
    project_dir = case_dir / "tmp_mcrl2project"
    spec_file_path, _ = create_folder_and_file(project_dir, mcrl2code)

    # 4) 下面 subprocess 的路径全部改成用 project_dir
    lps_path = project_dir / "bpmn2mcrl2project_spec.lps"
    pbes_path = project_dir / "bpmn2mcrl2project_spec.pbes"
    evidence_lps = project_dir / "bpmn2mcrl2project_spec.pbes.evidence.lps"
    evidence_lts = project_dir / "bpmn2mcrl2project_spec.pbes.evidence.lts"

    subprocess.run(["mcrl22lps", "-v", str(spec_file_path), str(lps_path)])

    subprocess.run([
        "lps2pbes", "-v",
        str(lps_path),
        "-f", str(chosen_mcf),
        str(pbes_path),
        "-c"
    ])

    trueoffalse = subprocess.run(
        ["pbes2bool", str(pbes_path), "-f", str(lps_path)],
        capture_output=True, text=True
    ).stdout.rstrip("\n")

    print(trueoffalse)
    print("\n")

    subprocess.run(["lps2lts", str(evidence_lps), str(evidence_lts)])

    counterexample = subprocess.run(
        ["ltsinfo", str(evidence_lts), "-a"],
        capture_output=True,
        text=True
    ).stderr.strip()

    print(counterexample)

    # 分行处理
    lines = counterexample.strip().splitlines()

    # 找到"关键行"的位置（用strip防止空格问题）
    idx = None
    for i, line in enumerate(lines):
        if line.strip() == "The action labels of this transition system:":
            idx = i + 1
            break

    if idx is None:
        print("没找到关键行")
        action_labels = []
    else:
        action_labels = lines[idx:]

    # 处理成想要的格式
    result = []
    for label in action_labels:
        label = label.strip()
        if not label or label == "tau":
            continue
        if "|" in label:
            label = label.split("|")[0]
        result.append(label)

    print(result)

