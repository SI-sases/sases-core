from core.services.node_chat_service import is_node_gap_text


def test_node_gap_detection_chinese_and_protocol():
    assert is_node_gap_text("当前节点目录没有这个节点，无法完成")
    assert is_node_gap_text("缺少所需能力，NODE_GAP")
    assert is_node_gap_text("该节点不存在")


def test_normal_graph_reply_is_not_node_gap():
    assert not is_node_gap_text("已添加立方体节点并连接输出")
    assert not is_node_gap_text("运行成功，结果已输出")


def test_mentions_of_nodes_do_not_trigger_gap():
    assert not is_node_gap_text("请确认使用哪个节点")
