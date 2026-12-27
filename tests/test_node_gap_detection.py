from core.services.node_chat_service import is_explicit_add_request, is_node_gap_text


def test_explicit_add_request_is_detected():
    assert is_explicit_add_request("请添加一个立方体节点")
    assert is_explicit_add_request("帮我加入音乐乐谱节点")
    assert not is_explicit_add_request("怎么添加节点")
    assert not is_explicit_add_request("我想要一个立方体效果")


def test_node_gap_detection_chinese_and_protocol():
    assert is_node_gap_text("当前节点目录没有这个节点，无法完成")
    assert is_node_gap_text("缺少所需能力，NODE_GAP")
    assert is_node_gap_text("该节点不存在")


def test_normal_graph_reply_is_not_node_gap():
    assert not is_node_gap_text("已添加立方体节点并连接输出")
    assert not is_node_gap_text("运行成功，结果已输出")


def test_mentions_of_nodes_do_not_trigger_gap():
    assert not is_node_gap_text("请确认使用哪个节点")
