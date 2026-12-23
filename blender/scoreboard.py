"""A map's scoreboard, read from the map's own scripts: which of its objects show each team's score.

A Forge map draws a score with objects (the segments of a digit) that one of its script graphs removes and spawns
again: the graph reads a team's score, compares it with a number, and where they are equal spawns a chain of
objects. This reads those chains and nothing else, so what it says is the script's own: {team: {score: the objects
(their place in the map's list) the map shows for it}}. A score the script compares with nothing has no objects: the
script removes them all and spawns none."""
import json

# The map file's field of script graphs, in it the list of graphs, and in a graph its text (JSON).
GRAPHS, GRAPH_LIST, GRAPH_TEXT = 7, 1, 4
# The node types and pins of the game's graphs that a score takes.
TEAM_SCORE, SCORE_PIN, EQUAL_PIN, TRUE_PIN, DONE_PIN = "Get Team Score", "Total Score", "Equal", "Execute If True", "ActionComplete"
SPAWN, SPAWN_PIN, COMPARED, TEAM, ENTRY = "Spawn Object", "Object To Spawn", "Operand B", "Team", "EntryId"
# No chain of a real graph is longer; a graph that loops is anyone's bytes.
LONGEST = 256


def graph_texts(fields):
    """The texts of a map's script graphs, from the map file's #7 as plain data (environment.plain)."""
    graphs = fields.get(GRAPH_LIST) if isinstance(fields, dict) else None
    texts = [graph.get(GRAPH_TEXT) for graph in graphs if isinstance(graph, dict)] if isinstance(graphs, list) else []
    return [text for text in texts if isinstance(text, str)]


def _values(data, found=None):
    """A node's own settings: every {dataKey, dataValue} at any depth of its data."""
    found = {} if found is None else found
    if isinstance(data, list):
        for entry in data:
            _values(entry, found)
    elif isinstance(data, dict):
        if "dataKey" in data:
            found[data["dataKey"]] = data.get("dataValue")
        for entry in data.values():
            _values(entry, found)
    return found


class Graph:
    """A script graph: its nodes by id, and its connections by the pin they leave and by the pin they enter."""

    def __init__(self, text):
        graph = json.loads(text)
        nodes = graph.get("Nodes") if isinstance(graph, dict) else None
        self.nodes = {node.get("m_nodeID"): node for node in nodes or [] if isinstance(node, dict)}
        self.leaving, self.entering = {}, {}
        for link in (graph.get("Connections") if isinstance(graph, dict) else None) or []:
            if isinstance(link, dict):
                self.leaving.setdefault((link.get("m_originNode"), link.get("m_originPin")), []).append(link.get("m_destinationNode"))
                self.entering.setdefault((link.get("m_destinationNode"), link.get("m_destinationPin")), []).append(link.get("m_originNode"))

    def kind(self, node):
        return (self.nodes.get(node) or {}).get("m_nodeType")

    def values(self, node):
        return _values((self.nodes.get(node) or {}).get("m_implementationNodeData"))

    def spawned(self, node):
        """The objects a chain of Spawn Object nodes spawns, from its first node on."""
        found = []
        for _ in range(LONGEST):
            if self.kind(node) != SPAWN:
                break
            for source in self.entering.get((node, SPAWN_PIN), [])[:1]:
                entry = self.values(source).get(ENTRY)
                if isinstance(entry, int) and not isinstance(entry, bool):
                    found.append(entry)
            node = (self.leaving.get((node, DONE_PIN)) or [None])[0]
        return sorted(set(found))

    def whole(self, node, key):
        """A node's setting when it is a whole number, else None."""
        value = self.values(node).get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
            return None
        return int(value)

    def shown(self, compare):
        """The objects spawned where a comparison holds: the chain its branch starts when it is true."""
        return sorted({index for branch in self.leaving.get((compare, EQUAL_PIN), [])
                       for first in self.leaving.get((branch, TRUE_PIN), []) for index in self.spawned(first)})

    def scores(self):
        """{team: {score: objects}} of this graph."""
        found = {}
        for node in self.nodes:
            team = self.whole(node, TEAM) if self.kind(node) == TEAM_SCORE else None
            for compare in self.leaving.get((node, SCORE_PIN), []) if team is not None else []:
                score, objects = self.whole(compare, COMPARED), self.shown(compare)
                if score is not None and objects:
                    found.setdefault(team, {})[score] = objects
        return found


def read(texts):
    """A map's scoreboard from its script graphs' texts, as the court file has it: {"teams": [{"team", "segments":
    every object that shows any of its scores, "scores": {score: the objects shown for it}}]}, the teams in order;
    None for a map whose scripts spawn nothing by a team's score. A graph that cannot be read is passed over."""
    teams = {}
    for text in texts or []:
        try:
            for team, scores in Graph(text).scores().items():
                teams.setdefault(team, {}).update(scores)
        except (ValueError, TypeError, AttributeError):
            continue
    if not teams:
        return None
    return {"teams": [{"team": team, "segments": sorted({index for objects in scores.values() for index in objects}),
                       "scores": {str(score): scores[score] for score in sorted(scores)}} for team, scores in sorted(teams.items())]}
