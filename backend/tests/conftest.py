"""Tests explicitly opt into Mock; the deployed app defaults to local Ollama."""
import os

os.environ["MODEL_PROVIDER"] = "mock"
os.environ["EMBEDDING_PROVIDER"] = "mock"
os.environ["WEB_RESEARCH_ENABLED"] = "false"
