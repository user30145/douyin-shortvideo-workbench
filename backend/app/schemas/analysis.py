from pydantic import BaseModel, Field


class Evidence(BaseModel):
    start: str
    end: str
    text: str


class StructureNode(BaseModel):
    type: str
    description: str
    evidence: Evidence


class Character(BaseModel):
    name_or_role: str
    identity: str
    goal: str
    relationship: str


class Pattern(BaseModel):
    pattern: str
    description: str


class VideoContentAnalysis(BaseModel):
    content_summary: str = Field(min_length=20, max_length=300)
    content_type: str
    themes: list[str] = Field(min_length=1, max_length=5)
    characters: list[Character]
    hook: StructureNode
    setup: StructureNode
    conflict: StructureNode
    emotion_progression: list[str]
    turning_points: list[StructureNode]
    climax: StructureNode
    ending: StructureNode
    rhythm_analysis: dict
    content_structure_scores: dict
    reusable_patterns: list[Pattern]
