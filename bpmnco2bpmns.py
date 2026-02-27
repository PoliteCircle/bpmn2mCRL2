import xml.etree.ElementTree as ET
import pm4py
import os


# 注册命名空间，防止写出 ns0, ns1
ET.register_namespace('bpmn', 'http://www.omg.org/spec/BPMN/20100524/MODEL')
ET.register_namespace('bpmndi', 'http://www.omg.org/spec/BPMN/20100524/DI')
ET.register_namespace('dc', 'http://www.omg.org/spec/DD/20100524/DC')
ET.register_namespace('di', 'http://www.omg.org/spec/DD/20100524/DI')
ET.register_namespace('camunda', 'http://camunda.org/schema/1.0/bpmn')
ET.register_namespace('modeler', 'http://camunda.org/schema/modeler/1.0')


def parse_bpmn(input_file):
    tree = ET.parse(input_file)
    root = tree.getroot()

    # 获取 collaboration 和其他信息
    collaboration = root.find('{http://www.omg.org/spec/BPMN/20100524/MODEL}collaboration')
    participants = collaboration.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}participant')
    message_flows = collaboration.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}messageFlow')

    processes = root.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}process')
    bpmndi = root.findall('{http://www.omg.org/spec/BPMN/20100524/DI}BPMNDiagram')

    return collaboration, participants, message_flows, processes, bpmndi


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
        print(f"Message Flow from {source_name} to {target_name}")


def main():
    input_file = 'D:\\bpmnco.bpmn'  # Input file location
    collaboration, participants, message_flows, processes, bpmndi = parse_bpmn(input_file)

    # 输出消息流的活动名称而不是 id
    output_message_flows(message_flows, processes)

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
        rpst = pm4py.convert_to_process_tree(bpmn)

        rpststr = str(rpst)
        rpststr = rpststr.replace("->", ".")
        rpststr = rpststr.replace("'", "")
        rpststr = rpststr.replace(" ", "")
        rpststr = rpststr.replace("+", "|")
        rpststr = rpststr.replace("X", "+")
        filename = os.path.splitext(bpmn_file)[0]
        print(f"RPST for {filename}: {rpststr}")
        # print(rpststr)


if __name__ == "__main__":
    main()
