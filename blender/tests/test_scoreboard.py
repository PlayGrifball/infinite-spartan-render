"""A map's scoreboard read from its script graphs: which objects show each team's score."""
import json

import scoreboard


def node(number, kind, **values):
    data = [{"subGroups": [None], "values": [{"dataKey": key.replace("_", " "), "dataType": "Int", "dataValue": value} for key, value in values.items()] or [None]}]
    return {"m_nodeID": number, "m_nodeType": kind, "m_implementationNodeData": data}


def link(origin, pin, destination, into):
    return {"m_originNode": origin, "m_originPin": pin, "m_destinationNode": destination, "m_destinationPin": into}


def board(team=0):
    """A graph as the game stores one: a team's score compared with 0 and with 1, each spawning a chain of objects."""
    nodes = [node(1, "Get Team Score", Team=team), node(2, "Compare", Operand_A=1, Operand_B=0), node(3, "Branch"), node(4, "Compare", Operand_B=1),
             node(5, "Branch"), node(10, "Spawn Object"), node(11, "Spawn Object"), node(12, "Spawn Object"), node(13, "Delete Object"),
             node(20, "Object Reference", EntryId=2011), node(21, "Object Reference", EntryId=2017), node(22, "Object Reference", EntryId=2019)]
    links = [link(1, "Total Score", 2, "Operand A"), link(1, "Total Score", 4, "Operand A"), link(2, "Equal", 3, "Condition"),
             link(4, "Equal", 5, "Condition"), link(3, "Execute If True", 10, "ActionStart"), link(3, "Execute If False", 5, "ActionStart"),
             link(10, "ActionComplete", 11, "ActionStart"), link(11, "ActionComplete", 13, "ActionStart"), link(5, "Execute If True", 12, "ActionStart"),
             link(22, "Object", 10, "Object To Spawn"), link(20, "Object", 11, "Object To Spawn"), link(21, "Object", 12, "Object To Spawn"),
             link(21, "Object", 13, "Object To Delete")]
    return json.dumps({"GraphType": "ForgeScriptingGraph", "Nodes": nodes, "Connections": links})


def test_a_teams_score_shows_the_objects_its_branch_spawns_in_a_chain_and_no_others():
    assert scoreboard.read([board()]) == {"teams": [{"team": 0, "segments": [2011, 2017, 2019], "scores": {"0": [2011, 2019], "1": [2017]}}]}


def test_the_teams_of_every_graph_are_read_in_order_and_a_graph_that_is_no_graph_is_passed_over():
    found = scoreboard.read(["not json", "[1, 2]", board(1), json.dumps({"Nodes": [node(1, "On Round Start")], "Connections": []}), board(0)])

    assert [team["team"] for team in found["teams"]] == [0, 1]
    assert found["teams"][1]["scores"] == {"0": [2011, 2019], "1": [2017]}


def test_a_map_whose_scripts_spawn_nothing_by_a_score_has_no_scoreboard():
    assert scoreboard.read([]) is None and scoreboard.read(None) is None
    assert scoreboard.read([json.dumps({"Nodes": [node(1, "Get Team Score", Team=0)], "Connections": []})]) is None
    unspawned = json.loads(board())
    unspawned["Connections"] = [c for c in unspawned["Connections"] if c["m_destinationPin"] != "Object To Spawn"]
    assert scoreboard.read([json.dumps(unspawned)]) is None


def test_a_chain_that_loops_ends_and_a_score_that_is_no_whole_number_is_none():
    looping = json.loads(board())
    looping["Connections"].append(link(11, "ActionComplete", 10, "ActionStart"))
    looping["Connections"] = [c for c in looping["Connections"] if c["m_destinationNode"] != 13 or c["m_destinationPin"] != "ActionStart"]
    assert scoreboard.read([json.dumps(looping)])["teams"][0]["scores"]["0"] == [2011, 2019]
    odd = json.loads(board())
    odd["Nodes"][1] = node(2, "Compare", Operand_B=0.5)
    odd["Nodes"][0] = node(1, "Get Team Score", Team=True)
    assert scoreboard.read([json.dumps(odd)]) is None


def test_the_graphs_texts_are_the_strings_of_the_map_files_graph_list():
    fields = {1: [{0: 0, 4: "a"}, {0: 1}, "x", {4: 7}, {0: 2, 4: "b"}]}

    assert scoreboard.graph_texts(fields) == ["a", "b"]
    assert scoreboard.graph_texts(None) == [] and scoreboard.graph_texts({1: "x"}) == []
