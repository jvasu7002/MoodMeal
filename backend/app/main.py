import asyncio

from fastapi import FastAPI, HTTPException
from fastapi import Depends
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from app.account import router as accounts, identity
from app.pages import router as pages
from app.protection import (
    Discovery, Question, protect_logs, validate_legacy, safe_answer, unsafe, SAFE_REPLY,
)
import httpx
import re

from app.services.restaurant_service import fetch_restaurants
from app.services.recommendation_service import recommend_restaurants
from app.rag_service import generate_rag_answer
from app.campaign_service import new_year_campaign_config


# =====================================================
# APP
# =====================================================

app = FastAPI(
    title="MoodMeal API",
    description="Backend API for MoodMeal",
    version="1.0.0",
)


# =====================================================
# Mobile clients and same-origin account pages do not need credentialed CORS.
protect_logs()
app.include_router(accounts)
app.include_router(pages)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse({"detail": "Invalid request fields."}, status_code=422)


@app.middleware("http")
async def private_responses(request, call_next):
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if not size.isdecimal() or len(size) > 6 or int(size) > 65536:
            return JSONResponse({"detail": "Invalid request size."}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'self'; script-src 'self'; "
        "connect-src 'self' https://identitytoolkit.googleapis.com; "
        "frame-ancestors 'none'; form-action 'none'; base-uri 'none'"
    )
    return response


@app.post("/ai-recommendation")
async def ask(body: Question, claims=Depends(identity)):
    try:
        result = await asyncio.wait_for(ai_recommendation(**body.model_dump()), 48)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Please retry later.") from None
    return {key: result[key] for key in ("recommendation", "restaurants", "restaurant_count")}


@app.post("/recommendations")
async def discover(body: Discovery, claims=Depends(identity)):
    try:
        result = await asyncio.wait_for(get_recommendations(**body.model_dump()), 24)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Please retry later.") from None
    return {"recommendations": result["recommendations"], "count": result["count"]}

# ROOT
# =====================================================

@app.get("/")
async def root():
    return {
        "message": "MoodMeal Backend is running 🚀",
        "status": "success",
    }


# =====================================================
# HEALTH CHECK
# =====================================================

@app.get("/health")
async def health_check():
    return {
        "status": "healthy"
    }


# =====================================================
# SEASONAL CAMPAIGN — public read-only configuration
# =====================================================

@app.get("/campaign/new-year-2027")
async def get_new_year_campaign():
    return new_year_campaign_config()


# =====================================================
# LOCATION
# =====================================================

@app.get("/location")
async def get_location(location: str):

    if not location.strip():
        raise HTTPException(
            status_code=400,
            detail="Location cannot be empty.",
        )

    url = "https://nominatim.openstreetmap.org/search"

    params = {
        "format": "json",
        "q": location,
        "limit": 1,
    }

    headers = {
        "User-Agent": "MoodMeal/1.0"
    }

    try:

        async with httpx.AsyncClient(
            timeout=10.0
        ) as client:

            response = await client.get(
                url,
                params=params,
                headers=headers,
            )

        if response.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=(
                    "Location service is "
                    "currently unavailable."
                ),
            )

        data = response.json()

        if not data:
            raise HTTPException(
                status_code=404,
                detail=(
                    f"Location '{location}' "
                    "not found."
                ),
            )

        result = data[0]

        return {
            "location": location,
            "display_name": result.get(
                "display_name"
            ),
            "latitude": float(
                result["lat"]
            ),
            "longitude": float(
                result["lon"]
            ),
        }

    except httpx.TimeoutException:

        raise HTTPException(
            status_code=504,
            detail="Location service timed out.",
        )

    except httpx.RequestError:

        raise HTTPException(
            status_code=502,
            detail=(
                "Could not connect to "
                "location service."
            ),
        )


# =====================================================
# RESTAURANTS
# =====================================================

@app.get("/restaurants")
async def get_restaurants(
    latitude: float,
    longitude: float,
    radius: float = 5,
):

    if radius <= 0:
        raise HTTPException(
            status_code=400,
            detail="Radius must be greater than 0 km.",
        )

    if radius > 50:
        raise HTTPException(
            status_code=400,
            detail="Maximum search radius is 50 km.",
        )

    try:

        restaurants = await fetch_restaurants(
            latitude=latitude,
            longitude=longitude,
            radius_km=radius,
        )

        return {
            "latitude": latitude,
            "longitude": longitude,
            "radius_km": radius,
            "count": len(restaurants),
            "restaurants": restaurants,
        }

    except ValueError as e:

        raise HTTPException(
            status_code=400,
            detail=str(e),
        )

    except Exception as e:

        print("Restaurant service unavailable.", flush=True)

        raise HTTPException(
            status_code=503,
            detail="Unable to load restaurants right now.",
        )


# =====================================================
# RESTAURANT RECOMMENDATIONS
# =====================================================

@app.get("/recommendations", deprecated=True)
async def get_recommendations(
    latitude: float,
    longitude: float,
    mood: str,
    preferred_distance: float = 5,
    favorite_cuisines: str = "",
):

    validate_legacy(Discovery, locals())
    if not mood.strip():
        raise HTTPException(
            status_code=400,
            detail="Mood cannot be empty.",
        )

    if preferred_distance <= 0:
        raise HTTPException(
            status_code=400,
            detail="Preferred distance must be greater than 0.",
        )

    if preferred_distance > 50:
        raise HTTPException(
            status_code=400,
            detail="Maximum search radius is 50 km.",
        )

    cuisines = []

    if favorite_cuisines.strip():

        cuisines = [
            cuisine.strip()
            for cuisine in favorite_cuisines.split(",")
            if cuisine.strip()
        ]

    restaurants_response = await get_restaurants(
        latitude=latitude,
        longitude=longitude,
        radius=preferred_distance,
    )

    restaurants = restaurants_response.get(
        "restaurants",
        [],
    )

    recommendations = recommend_restaurants(
        restaurants=restaurants,
        latitude=latitude,
        longitude=longitude,
        preferred_distance=preferred_distance,
        favorite_cuisines=cuisines,
        mood=mood,
    )

    return {
        "latitude": latitude,
        "longitude": longitude,
        "mood": mood,
        "preferred_distance": preferred_distance,
        "favorite_cuisines": cuisines,
        "count": len(recommendations),
        "recommendations": recommendations,
    }


# =====================================================
# EXTRACT EXPLICIT BUDGET
# =====================================================

def extract_budget_from_query(
    user_query: str,
):
    """
    Detect an explicitly mentioned budget
    from natural language.

    Examples:

    under ₹300       -> 300
    below 500        -> 500
    within 400       -> 400
    budget of 250    -> 250
    less than ₹350   -> 350
    """

    if not user_query:
        return None

    text = user_query.lower()

    patterns = [

        # under ₹300 / under 300
        r"(?:under|below|less than|within|upto|up to)"
        r"\s*(?:₹|rs\.?|inr)?\s*([0-9]+(?:\.[0-9]+)?)",

        # ₹300 budget
        r"(?:₹|rs\.?|inr)\s*([0-9]+(?:\.[0-9]+)?)"
        r"\s*(?:budget)?",

        # budget of 300 / budget ₹300
        r"budget\s*(?:of)?\s*(?:₹|rs\.?|inr)?"
        r"\s*([0-9]+(?:\.[0-9]+)?)",
    ]

    for pattern in patterns:

        match = re.search(
            pattern,
            text,
        )

        if match:

            try:
                value = float(
                    match.group(1)
                )

                if value > 0:
                    return value

            except ValueError:
                pass

    return None


# =====================================================
# CLEAN AI RESPONSE
# =====================================================

def clean_ai_response(
    answer: str,
):
    """
    Prevent internal/debug text from appearing
    as the actual recommendation.
    """

    if not answer:
        return ""

    answer = answer.strip()

    unwanted_prefixes = [
        "user safety:",
        "safety:",
        "safe",
        "unsafe",
    ]

    lowered = answer.lower()

    for prefix in unwanted_prefixes:

        if lowered.startswith(prefix):

            lines = answer.splitlines()

            useful_lines = []

            for line in lines:

                if not line.lower().startswith(
                    tuple(unwanted_prefixes)
                ):
                    useful_lines.append(line)

            answer = "\n".join(
                useful_lines
            ).strip()

    return answer


# =====================================================
# EXPLICIT LOCATION EXTRACTION
# =====================================================

async def geocode_place(place: str) -> dict:
    """Resolve a user-mentioned place into coordinates using Nominatim."""
    url = "https://nominatim.openstreetmap.org/search"
    headers = {
        "User-Agent": "MoodMeal/1.0 (restaurant discovery app)"
    }
    params = {
        "format": "jsonv2",
        "q": place,
        "limit": 1,
    }

    async with httpx.AsyncClient(timeout=12.0) as client:
        response = await client.get(url, params=params, headers=headers)
        response.raise_for_status()
        results = response.json()

    if not results:
        return {}

    result = results[0]
    return {
        "place": place,
        "display_name": result.get("display_name", place),
        "latitude": float(result["lat"]),
        "longitude": float(result["lon"]),
    }


def extract_explicit_places(user_query: str) -> list[str]:
    """Extract arbitrary user-mentioned places from restaurant-search queries.

    This deliberately does not use a hard-coded list of neighborhoods. The
    extracted text is passed to Nominatim, which resolves it to coordinates.
    """
    text = re.sub(r"\s+", " ", (user_query or "")).strip()
    if not text:
        return []

    lowered = text.lower()
    restaurant_intent = re.search(
        r"\b(rest\w*|cafes?|places|food spots|dhabas?|eateries|dining|"
        r"nearby|near me|where to eat|recommendations?)\b",
        lowered,
    )
    if not restaurant_intent:
        return []

    # Find a location phrase after a natural-language location cue. The phrase
    # itself is unrestricted, so new towns/areas/landmarks need no code change.
    cue_patterns = [
        r"\b(?:near|nearby|around|close to|in|at|within)\s+(.+)$",
        r"\b(?:rest\w*|cafes?|food spots|dhabas?|eateries|places)\s+"
        r"(?:near|around|in|at|of)\s+(.+)$",
    ]
    candidate = ""
    for pattern in cue_patterns:
        matches = list(re.finditer(pattern, text, flags=re.IGNORECASE))
        if matches:
            # Prefer the last cue: e.g. "restaurants near X for dinner".
            candidate = matches[-1].group(1).strip()
            break

    if not candidate:
        return []

    # Remove conversational endings and non-location constraints while keeping
    # place names as the user typed them for geocoding.
    candidate = re.sub(r"[?.!,;]+$", "", candidate).strip()
    candidate = re.split(
        r"\b(?:please|suggest|recommend|show|find|give me|tell me|"
        r"something|options?|for dinner|for lunch|for breakfast|"
        r"under\s+₹?\s*\d+|within my budget|with ratings?)\b",
        candidate,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0].strip(" ,.;:-")

    # Multiple areas can be separated by 'and', '&', or commas. Keep this
    # dynamic and bounded to avoid sending an unbounded number of geocoding calls.
    parts = re.split(r"\s+(?:and|&)\s+|\s*,\s*", candidate, flags=re.IGNORECASE)
    places: list[str] = []
    for part in parts:
        part = part.strip(" .,'\"-:")
        part = re.sub(r"^(?:the area of|area of)\s+", "", part, flags=re.IGNORECASE)
        if len(part) >= 3 and part.lower() not in {"restaurant", "restaurants", "food", "places"}:
            if part.casefold() not in {p.casefold() for p in places}:
                places.append(part)
        if len(places) >= 3:
            break
    return places


# =====================================================
# AI RECOMMENDATION
# =====================================================

@app.get("/ai-recommendation", deprecated=True)
async def ai_recommendation(
    user_query: str,
    mood: str,
    diet: str,
    cuisine: str,
    budget: float,
    latitude: float | None = None,
    longitude: float | None = None,
    radius_km: float = 5,
):

    # =================================================
    validate_legacy(Question, locals())
    if any(unsafe(value) for value in (user_query, mood, diet, cuisine)):
        return {"recommendation": SAFE_REPLY, "restaurants": [], "restaurant_count": 0}
    # BUDGET DETECTION
    # =================================================

    explicit_budget = extract_budget_from_query(
        user_query
    )


    # =================================================
    # EFFECTIVE BUDGET
    # =================================================

    if explicit_budget is not None:

        effective_budget = explicit_budget

    else:

        effective_budget = budget


    # =================================================
    # RAG + LLM
    # =================================================

    try:

        answer = await asyncio.wait_for(asyncio.to_thread(generate_rag_answer,

            user_query=user_query,

            mood=mood,

            diet=diet,

            cuisine=cuisine,

            budget=effective_budget,
        ), timeout=29)

    except Exception as e:

        print(
            "AI service unavailable.",
            flush=True,
        )

        raise HTTPException(
            status_code=503,
            detail=(
                "AI recommendation service "
                "is temporarily unavailable."
            ),
        )


    # =================================================
    # CLEAN RESPONSE
    # =================================================

    answer = safe_answer(clean_ai_response(answer))


    # =================================================
    # OPTIONAL RESTAURANT RECOMMENDATIONS
    # Use explicitly mentioned areas when present; otherwise use GPS.
    # =================================================

    restaurants = []
    explicit_places = extract_explicit_places(user_query)
    search_points = []

    if explicit_places:
        for place in explicit_places[:3]:
            try:
                resolved = await geocode_place(place)
                if resolved:
                    search_points.append(resolved)
                else:
                    print("Place lookup failed.", flush=True)
            except Exception as e:
                print("Place lookup failed.", flush=True)
    elif latitude is not None and longitude is not None:
        search_points.append({
            "place": "Current location",
            "latitude": latitude,
            "longitude": longitude,
        })

   
    # Search each requested area independently with an overall time limit.
    seen_restaurants = set()

    deadline = asyncio.get_running_loop().time() + 12
    for point in search_points:
        try:
            point_lat = point["latitude"]
            point_lon = point["longitude"]

            nearby_restaurants = await asyncio.wait_for(
                fetch_restaurants(
                    latitude=point_lat,
                    longitude=point_lon,
                    radius_km=radius_km,
                ),
                timeout=max(0.01, deadline - asyncio.get_running_loop().time()),
            )

            ranked = recommend_restaurants(
                restaurants=nearby_restaurants,
                latitude=point_lat,
                longitude=point_lon,
                preferred_distance=radius_km,
                favorite_cuisines=[
                    cuisine
                ] if cuisine.strip().lower() != "any" else [],
                mood=mood,
            )

            for restaurant in ranked:
                raw = restaurant.get("restaurant", restaurant)
                tags = raw.get("tags", {}) if isinstance(raw, dict) else {}
                name = restaurant.get("name") or tags.get("name") or ""
                raw_id = raw.get("id") if isinstance(raw, dict) else None
                dedupe_key = str(raw_id or name).strip().lower()

                if not dedupe_key or dedupe_key in seen_restaurants:
                    continue

                seen_restaurants.add(dedupe_key)
                restaurant["matched_area"] = point.get("place", "Nearby")
                restaurants.append(restaurant)

        except asyncio.TimeoutError:
            print("Restaurant search timed out.", flush=True)
        except Exception as e:
            print("Restaurant search failed.", flush=True)

    # Keep the response concise and predictable for the Flutter UI.
    restaurants = restaurants[:10]



    # =================================================
    # FINAL RESPONSE
    # =================================================

    return {

        "user_query": user_query,

        "mood": mood,

        "diet": diet,

        "cuisine": cuisine,

        "profile_budget": budget,

        "explicit_budget": explicit_budget,

        "budget": effective_budget,

        "recommendation": answer,

        "restaurants": restaurants,

        "restaurant_count": len(
            restaurants
        ),
    }