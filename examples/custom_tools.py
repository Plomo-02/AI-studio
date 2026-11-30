"""Funzioni Python come tool HTTP: python examples/custom_tools.py --port 8766."""

import argparse

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI(title="I miei tool Python")


class SommaInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    a: float
    b: float


class TestoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    testo: str = Field(max_length=10000)


def somma(a: float, b: float) -> float:
    return a + b


def normalizza_testo(testo: str) -> str:
    return " ".join(testo.split()).casefold()


@app.post("/somma")
def endpoint_somma(args: SommaInput):
    return {"risultato": somma(args.a, args.b)}


@app.post("/normalizza_testo")
def endpoint_normalizza(args: TestoInput):
    return {"testo": normalizza_testo(args.testo)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    options = parser.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=options.port)
