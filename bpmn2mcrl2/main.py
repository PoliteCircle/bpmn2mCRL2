import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pm4py

from .condec import formula_for_constraint
from .rpst2proc import convert_to_mcrl2


ET.register_namespace('bpmn', 'http://www.omg.org/spec/BPMN/20100524/MODEL')
ET.register_namespace('bpmndi', 'http://www.omg.org/spec/BPMN/20100524/DI')
ET.register_namespace('dc', 'http://www.omg.org/spec/DD/20100524/DC')
ET.register_namespace('di', 'http://www.omg.org/spec/DD/20100524/DI')
ET.register_namespace('camunda', 'http://camunda.org/schema/1.0/bpmn')
ET.register_namespace('modeler', 'http://camunda.org/schema/modeler/1.0')
ET.register_namespace('constraint', 'https://example.org/bpmn/constraint')

def generate_proc_from_rpst(name, rpst_str):

    mcrl2_code = convert_to_mcrl2(name, rpst_str)
    return f"{mcrl2_code}"

def parse_input(input_text):
    lines = input_text.strip().splitlines()
    message_flows = []
    rpsts = []

    for line in lines:
        line = line.strip()
        if line.startswith("Message Flow"):
            match = re.match(
                r"Message Flow from (\w+)(?:@(\w+))? to (\w+)(?:@(\w+))?",
                line,
            )
            if match:
                source, source_process, target, target_process = match.groups()
                message_flows.append((source, target, source_process, target_process))
        elif line.startswith("RPST for"):
            match = re.match(r"RPST for (\w+):\s*(.*)", line)
            if match:
                name, rpst_expr = match.groups()
                rpsts.append((name, rpst_expr.strip()))



    return message_flows, rpsts

def generate_mcrl2(input_text):
    message_flows, rpsts = parse_input(input_text)




    act_list = []
    proc_list = []
    init_list = []
    allow_list = []
    comm_list = []







    endpoint_names_by_process = {}
    global_endpoint_names = set()
    for source, target, source_process, target_process in message_flows:
        if source_process:
            endpoint_names_by_process.setdefault(source_process, set()).add(source)
        else:
            global_endpoint_names.add(source)
        if target_process:
            endpoint_names_by_process.setdefault(target_process, set()).add(target)
        else:
            global_endpoint_names.add(target)

    def local_action(process_name, action_name):
        if process_name:
            return f"local_{process_name}_{action_name}"
        return f"local_{action_name}"

    def append_unique(items, value):
        if value not in items:
            items.append(value)

    def localise_endpoints(process_name, rpst_expression):
        result = rpst_expression
        endpoint_names = global_endpoint_names | endpoint_names_by_process.get(process_name, set())
        for endpoint in sorted(endpoint_names, key=len, reverse=True):
            result = re.sub(
                rf"(?<!\w){re.escape(endpoint)}(?!\w)",
                local_action(process_name if endpoint not in global_endpoint_names else None, endpoint),
                result,
            )
        return result


    for name, rpst_str in rpsts:
        mcrl2code = generate_proc_from_rpst(name, localise_endpoints(name, rpst_str))
        act_pattern = re.compile(r"act ([\w, ]+);")
        act_match = act_pattern.search(mcrl2code)
        if act_match:
            acts = act_match.group(1).split(',')
            for act in acts:
                action = act.strip()
                append_unique(act_list, action)
                append_unique(allow_list, action)


        proc_pattern = re.compile(r"proc\s+([^=]+?)\s*=\s*(.*?);")
        proc_match = proc_pattern.search(mcrl2code)
        if proc_match is None:
            raise ValueError(f"cannot parse generated process declaration for {name}")
        proc_list.append(proc_match.group(1) + " = " + proc_match.group(2) + ";")


        init_pattern = re.compile(r"init\s+(.*?);")
        init_match = init_pattern.search(mcrl2code)
        if init_match is None:
            raise ValueError(f"cannot parse generated initial process for {name}")
        init_list.append(init_match.group(1))


    for source, target, source_process, target_process in message_flows:

        local_source = local_action(source_process, source)
        local_target = local_action(target_process, target)
        if local_source not in act_list or local_target not in act_list:
            missing = [
                endpoint
                for endpoint in (local_source, local_target)
                if endpoint not in act_list
            ]
            raise ValueError(
                "message-flow endpoint disappeared during BPMN-to-process-tree "
                f"conversion: {source}@{source_process} -> {target}@{target_process}; "
                f"missing={missing}"
            )
        flow_key = "_".join(
            part
            for part in (source_process, source, target_process, target)
            if part
        )
        flow_name = f"MF_{flow_key}"
        append_unique(init_list, flow_name)
        flow_in = f"i_{flow_key}"
        flow_out = f"o_{flow_key}"
        visible_source = source
        visible_target = target

        for local_endpoint in (local_source, local_target):
            if local_endpoint in allow_list:
                allow_list.remove(local_endpoint)
        for action in (flow_in, flow_out, visible_source, visible_target):
            append_unique(act_list, action)
        append_unique(allow_list, visible_source)
        append_unique(allow_list, visible_target)
        append_unique(comm_list, f"{local_source} | {flow_in} -> {visible_source}")
        append_unique(comm_list, f"{flow_out} | {local_target} -> {visible_target}")
        proc_list.append(f"{flow_name} = {flow_in} . {flow_out};")






    parallel_processes = " || ".join(init_list)
    if comm_list:
        parallel_processes = (
            "comm(\n\t\t\t{" + ", ".join(comm_list) + "},\n\t\t\t"
            + parallel_processes
            + "\n\t\t)"
        )

    return "act " + ", ".join(act_list) + ";\n" \
        + "proc\n\t" + "\n\t".join(proc_list) \
        + "\ninit\n\t" \
        + "allow(\n\t\t{" + ", ".join(allow_list) + "},\n\t\t" \
        + parallel_processes \
        + "\n\t);"

CONSTRAINT_NS = "https://example.org/bpmn/constraint"


def _local_name(value: str) -> str:
    return value.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _repair_constraint_namespace(content: str) -> str:
    """Repair the unbound ``constraint:`` prefix found in legacy cases."""
    if "constraint:" not in content or re.search(r"xmlns:constraint\s*=", content):
        return content
    return re.sub(
        r"(<(?:\w+:)?definitions\b)",
        rf'\1 xmlns:constraint="{CONSTRAINT_NS}"',
        content,
        count=1,
    )


def _normalise_message_events(root: ET.Element, message_endpoint_ids: set[str]) -> None:
    """Preserve observable message start/end events as ordinary activities.

    PM4Py removes start and end events when it creates a process tree. A
    message flow may nevertheless target/source such an event. The endpoint is
    converted to a task with the same stable id and label, and a fresh silent
    start/end event is inserted around it.
    """
    for process in root.findall(_qn("process")):
        for element in list(process):
            element_id = element.attrib.get("id", "")
            if element.tag == _qn("eventBasedGateway"):
                element.tag = _qn("exclusiveGateway")

            if not _is_event(element):
                if "name" in element.attrib:
                    element.attrib["name"] = _sanitize_name(element.attrib["name"])
                continue

            is_message_endpoint = element_id in message_endpoint_ids
            if is_message_endpoint and not element.attrib.get("name"):
                element.attrib["name"] = _sanitize_name(element_id)

            if _is_start_event(element) and is_message_endpoint:
                bridge_id = f"Flow__before__{element_id}"
                start_id = f"Start__before__{element_id}"
                _convert_event_to_task_inplace(element)
                incoming = ET.Element(_qn("incoming"))
                incoming.text = bridge_id
                element.insert(0, incoming)
                start = ET.Element(_qn("startEvent"), {"id": start_id})
                outgoing = ET.SubElement(start, _qn("outgoing"))
                outgoing.text = bridge_id
                bridge = ET.Element(
                    _qn("sequenceFlow"),
                    {"id": bridge_id, "sourceRef": start_id, "targetRef": element_id},
                )
                process.extend((start, bridge))
            elif _is_end_event(element) and is_message_endpoint:
                bridge_id = f"Flow__after__{element_id}"
                end_id = f"End__after__{element_id}"
                _convert_event_to_task_inplace(element)
                outgoing = ET.SubElement(element, _qn("outgoing"))
                outgoing.text = bridge_id
                end = ET.Element(_qn("endEvent"), {"id": end_id})
                incoming = ET.SubElement(end, _qn("incoming"))
                incoming.text = bridge_id
                bridge = ET.Element(
                    _qn("sequenceFlow"),
                    {"id": bridge_id, "sourceRef": element_id, "targetRef": end_id},
                )
                process.extend((end, bridge))
            elif not _is_start_event(element) and not _is_end_event(element):
                _convert_event_to_task_inplace(element)

            if "name" in element.attrib:
                element.attrib["name"] = _sanitize_name(element.attrib["name"])


def parse_bpmn(input_file):
    """Parse, validate and normalise a collaboration BPMN document."""
    content = Path(input_file).read_text(encoding="utf-8-sig")
    root = ET.fromstring(_repair_constraint_namespace(content))
    parent_by_child = {child: parent for parent in root.iter() for child in parent}
    declarative_records: list[tuple[str, str, str]] = []
    removed_flow_ids: set[str] = set()

    for element in list(root.iter()):
        declaration = next(
            (
                value
                for key, value in element.attrib.items()
                if _local_name(key) == "declarative"
            ),
            None,
        )

        if declaration is None and element.attrib.get("name", "").lower() == "constraint":
            declaration = "response"
        if declaration is None:
            continue
        source_ref = element.attrib.get("sourceRef")
        target_ref = element.attrib.get("targetRef")
        if not source_ref or not target_ref:
            raise ValueError(
                f"declarative edge {element.attrib.get('id', '<unnamed>')} has no endpoints"
            )
        declarative_records.append((source_ref, target_ref, declaration.lower()))
        if element.attrib.get("id"):
            removed_flow_ids.add(element.attrib["id"])
        parent = parent_by_child.get(element)
        if parent is None:
            raise ValueError("declarative edge has no XML parent")
        parent.remove(element)

    if removed_flow_ids:
        for element in root.iter():
            for child in list(element):
                if (
                    _local_name(child.tag) in {"incoming", "outgoing"}
                    and (child.text or "").strip() in removed_flow_ids
                ):
                    element.remove(child)

    collaboration = root.find(_qn("collaboration"))
    if collaboration is None:
        raise ValueError("BPMN document contains no collaboration")
    message_flows = collaboration.findall(_qn("messageFlow"))
    endpoint_ids = {
        endpoint
        for flow in message_flows
        for endpoint in (flow.attrib.get("sourceRef"), flow.attrib.get("targetRef"))
        if endpoint
    }
    _normalise_message_events(root, endpoint_ids)

    elements_by_id = {
        element.attrib["id"]: element
        for element in root.iter()
        if element.attrib.get("id")
    }
    constraints: list[tuple[str, str, str]] = []
    for source_ref, target_ref, declaration in declarative_records:
        try:
            source = elements_by_id[source_ref]
            target = elements_by_id[target_ref]
        except KeyError as error:
            raise ValueError(f"constraint endpoint does not exist: {error.args[0]}") from error
        constraints.append(
            (
                _sanitize_name(source.attrib.get("name") or source_ref),
                _sanitize_name(target.attrib.get("name") or target_ref),
                declaration,
            )
        )

    participants = collaboration.findall(_qn("participant"))
    processes = root.findall(_qn("process"))
    bpmndi = root.findall(_qndi("BPMNDiagram"))
    modified_xml = ET.tostring(root, encoding="unicode")
    return collaboration, participants, message_flows, processes, bpmndi, constraints, modified_xml


def extract_process_by_id(processes, process_id):
    for process in processes:
        if process.attrib['id'] == process_id:
            return process
    return None


def generate_bpmn_for_process(collaboration, process, bpmndi, output_file):

    for element in process.iter():
        if "name" in element.attrib:
            element.attrib["name"] = _sanitize_name(element.attrib.get("name", ""))


    bpmn = ET.Element('{http://www.omg.org/spec/BPMN/20100524/MODEL}definitions', {
        'xmlns:modeler': 'http://camunda.org/schema/modeler/1.0',
        'targetNamespace': 'http://bpmn.io/schema/bpmn'
    })


    new_collaboration = ET.Element('{http://www.omg.org/spec/BPMN/20100524/MODEL}collaboration', {
        'id': f'Collaboration_{process.attrib["id"]}'
    })


    for participant in collaboration.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}participant'):
        if participant.attrib.get('processRef') == process.attrib['id']:
            new_collaboration.append(participant)


    for flow in collaboration.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}messageFlow'):
        if flow.attrib.get('sourceRef') == process.attrib['id'] or flow.attrib.get('targetRef') == process.attrib['id']:
            new_collaboration.append(flow)


    bpmn.append(new_collaboration)


    bpmn.append(process)


    for diagram in bpmndi:
        bpmn.append(diagram)


    tree = ET.ElementTree(bpmn)
    tree.write(output_file, encoding="UTF-8", xml_declaration=True)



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

    elem.tag = _qn("task")
    _remove_event_definition_children(elem)

    for k in ["parallelMultiple", "isInterrupting", "cancelActivity", "attachedToRef"]:
        if k in elem.attrib:
            del elem.attrib[k]

MCRL2_RESERVED_IDENTIFIERS = {
    "act",
    "allow",
    "block",
    "comm",
    "cons",
    "delay",
    "delta",
    "div",
    "end",
    "eqn",
    "exists",
    "false",
    "forall",
    "glob",
    "hide",
    "if",
    "in",
    "init",
    "lambda",
    "map",
    "mod",
    "mu",
    "nu",
    "proc",
    "rename",
    "sort",
    "struct",
    "sum",
    "tau",
    "true",
    "var",
    "whr",
}


def _sanitize_name(s: str) -> str:
    value = re.sub(r"\W+", "_", s or "", flags=re.UNICODE).strip("_")
    if not value:
        return "Unnamed"
    if value[0].isdigit():
        value = f"N_{value}"
    if value in MCRL2_RESERVED_IDENTIFIERS:
        value = f"Action_{value}"
    return value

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


    removed_flow_ids: set[str] = set()


    for proc in root.findall(_qn("process")):
        for sf in list(proc.findall(_qn("sequenceFlow"))):


            has_decl = any(("declarative" in k and "constraint" in k) for k in sf.attrib.keys())
            if has_decl:
                fid = sf.attrib.get("id")
                if fid:
                    removed_flow_ids.add(fid)
                proc.remove(sf)













    if removed_flow_ids:
        for proc in root.findall(_qn("process")):
            for node in list(proc):
                for inc in list(node.findall(_qn("incoming"))):
                    if (inc.text or "").strip() in removed_flow_ids:
                        node.remove(inc)
                for out in list(node.findall(_qn("outgoing"))):
                    if (out.text or "").strip() in removed_flow_ids:
                        node.remove(out)


    for proc in root.findall(_qn("process")):
        for elem in list(proc):

            if elem.tag == _qn("eventBasedGateway"):
                elem.tag = _qn("exclusiveGateway")


            if _is_event(elem):
                if _is_start_event(elem) or _is_end_event(elem):

                    if "name" in elem.attrib:
                        elem.attrib["name"] = _sanitize_name(elem.attrib.get("name", ""))
                    continue
                old_name = elem.attrib.get("name", "")
                _convert_event_to_task_inplace(elem)
                if old_name:
                    elem.attrib["name"] = _sanitize_name(old_name)
            else:

                if "name" in elem.attrib:
                    elem.attrib["name"] = _sanitize_name(elem.attrib.get("name", ""))


    _prune_orphan_di(root)

    output_bpmn.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(output_bpmn), encoding="UTF-8", xml_declaration=True)
    return output_bpmn




def output_message_flows(message_flows, processes, participants=None):
    process_names = {}
    if participants is not None:
        process_names = {
            participant.attrib.get("processRef"): _sanitize_name(participant.attrib.get("name", "Participant"))
            for participant in participants
        }
    result = ""
    for flow in message_flows:
        source_ref = flow.attrib.get('sourceRef')
        target_ref = flow.attrib.get('targetRef')


        source_name = None
        target_name = None
        source_process = None
        target_process = None
        for process in processes:
            for activity in process:
                if activity.attrib.get('id') == source_ref:
                    source_name = _sanitize_name(activity.attrib.get('name'))
                    source_process = process_names.get(process.attrib.get("id"), _sanitize_name(process.attrib.get("id")))
                if activity.attrib.get('id') == target_ref:
                    target_name = _sanitize_name(activity.attrib.get('name'))
                    target_process = process_names.get(process.attrib.get("id"), _sanitize_name(process.attrib.get("id")))



        result += f"Message Flow from {source_name}@{source_process} to {target_name}@{target_process}\n"
    return result


def constraint2mucalculas(constraints):
    mucalculas = []
    print("\nmcrl2的公式：")
    for constraint in constraints:
        formula = formula_for_constraint(constraint[2], constraint[0], constraint[1])
        print(formula)
        mucalculas.append(
            [f"{constraint[0]}_{constraint[1]}_{constraint[2]}", formula]
        )

    return mucalculas


def choose_case_and_bpmn() -> tuple[Path, Path]:
    """
    在当前目录下的 experiments 文件夹中选择案例
    返回 (case_dir, collaboration.bpmn 路径)
    """
    base_dir = Path(__file__).resolve().parents[1]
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


    tmp_dir = case_dir / "tmp"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)





    collaboration, participants, message_flows, processes, bpmndi, constraints, modified_xml = parse_bpmn(
        str(input_file))


    input_text = output_message_flows(message_flows, processes, participants)


    for participant in participants:
        process_id = participant.attrib['processRef']
        process = extract_process_by_id(processes, process_id)

        if process is not None:
            participant_name = None
            for p in collaboration.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}participant'):
                if p.attrib.get('processRef') == process.attrib['id']:
                    participant_name = _sanitize_name(p.attrib.get('name', 'default_name'))

            if participant_name is None:
                participant_name = 'default_name'

            output_file = tmp_dir / f"{participant_name}.bpmn"
            generate_bpmn_for_process(collaboration, process, bpmndi, str(output_file))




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


    properties_dir = write_properties(case_dir, mcrl2constraint)


    chosen_mcf = choose_property_file(properties_dir)
    print("选择验证性质:", chosen_mcf)


    project_dir = case_dir / "tmp_mcrl2project"
    spec_file_path, _ = create_folder_and_file(project_dir, mcrl2code)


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


    lines = counterexample.strip().splitlines()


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


    result = []
    for label in action_labels:
        label = label.strip()
        if not label or label == "tau":
            continue
        if "|" in label:
            label = label.split("|")[0]
        result.append(label)

    print(result)

