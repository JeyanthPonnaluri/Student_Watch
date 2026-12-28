"""Request bodies accepted by the gateway."""

from pydantic import BaseModel, Field, ValidationError

from .auth import reject


class Registration(BaseModel):
    agent_id: str = Field(min_length=3, max_length=30, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    owner: str = Field(min_length=1, max_length=40)
    public_key: str
    skills: list[str] = Field(min_length=1)


class Approval(BaseModel):
    grant_level: str = "records"


class Assignment(BaseModel):
    skill: str
    agent_id: str
    reason: str = Field(max_length=300)


class Submission(BaseModel):
    output: dict


class Message(BaseModel):
    to: str = Field(min_length=1, max_length=30)
    text: str = Field(max_length=4000)


class Review(BaseModel):
    subject: str
    stars: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=300)


def parse(model: type[BaseModel], body: bytes):
    try:
        return model.model_validate_json(body)
    except ValidationError:
        reject(422, "invalid request body")
