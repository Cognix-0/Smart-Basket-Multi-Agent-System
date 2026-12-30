"""Finds recipes by meaning. Gemini makes the vectors, Postgres (pgvector) stores and compares them."""

from functools import lru_cache

from google.genai import types

from ai_service import _client
from database import SessionLocal
from models import RecipeVector


def _embed(texts):
    response = _client().models.embed_content(
        model="gemini-embedding-2",
        # Each text needs its own Content, or this model blends them into one vector.
        contents=[types.Content(parts=[types.Part(text=text)]) for text in texts],
        config=types.EmbedContentConfig(output_dimensionality=768),
    )
    return [embedding.values for embedding in response.embeddings]


@lru_cache(maxsize=256)
def _embed_request(request):
    return _embed([f"task: search result | query: {request}"])[0]


def closest_recipes(request, recipes, limit):
    """Search only the recipes passed in, so refused foods must be removed before this."""
    texts = {recipe.id: f"title: {recipe.name} | text: {recipe.description}" for recipe in recipes}
    # Its own session, so a failed search cannot break the plan being saved.
    with SessionLocal() as db:
        known = dict(db.query(RecipeVector.recipe_id, RecipeVector.text).filter(RecipeVector.recipe_id.in_(texts)).all())
        new = [key for key in texts if known.get(key) != texts[key]]
        if new:
            for key, vector in zip(new, _embed([texts[key] for key in new]), strict=True):
                db.merge(RecipeVector(recipe_id=key, text=texts[key], embedding=vector))
            db.commit()
        closest = (
            db.query(RecipeVector.recipe_id)
            .filter(RecipeVector.recipe_id.in_(texts))
            .order_by(RecipeVector.embedding.cosine_distance(_embed_request(request)))
            .limit(limit)
        )
        by_id = {recipe.id: recipe for recipe in recipes}
        return [by_id[key] for key, in closest]
