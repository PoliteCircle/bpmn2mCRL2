import xml.etree.ElementTree as ET
import pm4py
import os



ET.register_namespace('bpmn', 'http://www.omg.org/spec/BPMN/20100524/MODEL')
ET.register_namespace('bpmndi', 'http://www.omg.org/spec/BPMN/20100524/DI')
ET.register_namespace('dc', 'http://www.omg.org/spec/DD/20100524/DC')
ET.register_namespace('di', 'http://www.omg.org/spec/DD/20100524/DI')
ET.register_namespace('camunda', 'http://camunda.org/schema/1.0/bpmn')
ET.register_namespace('modeler', 'http://camunda.org/schema/modeler/1.0')


def parse_bpmn(input_file):
    tree = ET.parse(input_file)
    root = tree.getroot()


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


def output_message_flows(message_flows, processes):
    for flow in message_flows:
        source_ref = flow.attrib.get('sourceRef')
        target_ref = flow.attrib.get('targetRef')


        source_name = None
        target_name = None
        for process in processes:
            for activity in process:
                if activity.attrib.get('id') == source_ref:
                    source_name = activity.attrib.get('name')
                if activity.attrib.get('id') == target_ref:
                    target_name = activity.attrib.get('name')


        print(f"Message Flow from {source_name} to {target_name}")


def main():
    input_file = 'D:\\bpmnco.bpmn'
    collaboration, participants, message_flows, processes, bpmndi = parse_bpmn(input_file)


    output_message_flows(message_flows, processes)


    for participant in participants:
        process_id = participant.attrib['processRef']
        process = extract_process_by_id(processes, process_id)

        if process is not None:

            participant_name = None
            for participant in collaboration.findall('{http://www.omg.org/spec/BPMN/20100524/MODEL}participant'):
                if participant.attrib.get('processRef') == process.attrib['id']:
                    participant_name = participant.attrib.get('name', 'default_name')


            if participant_name is None:
                participant_name = 'default_name'

            output_file = f"{participant_name}.bpmn"
            generate_bpmn_for_process(collaboration, process, bpmndi, output_file)



    bpmn_files = [f for f in os.listdir() if f.endswith(".bpmn")]


    for bpmn_file in bpmn_files:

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



if __name__ == "__main__":
    main()
