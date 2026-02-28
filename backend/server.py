from fastapi import FastAPI, APIRouter, HTTPException, Depends, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, EmailStr, ConfigDict
from typing import List, Optional
from datetime import datetime, timezone, timedelta
from passlib.context import CryptContext
from jose import JWTError, jwt

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

app = FastAPI(title="Restaurant Finder API")
api_router = APIRouter(prefix="/api")

SECRET_KEY = os.environ.get("JWT_SECRET_KEY", "your-secret-key-change-in-production")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30 * 24 * 60

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security = HTTPBearer()

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Models
class UserCreate(BaseModel):
    email: EmailStr
    password: str
    name: str

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class User(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    email: str
    name: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class Token(BaseModel):
    access_token: str
    token_type: str
    user: User

class Restaurant(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    name: str
    city: str
    cuisine: str
    address: str
    description: str
    image: str
    rating: float
    price_level: str
    upvotes: int = 0
    downvotes: int = 0
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class Review(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    restaurant_id: str
    user_id: str
    user_name: str
    rating: float
    comment: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class ReviewCreate(BaseModel):
    rating: float = Field(ge=1, le=5)
    comment: str

class VoteCreate(BaseModel):
    vote_type: str  # "upvote" or "downvote"

# Helper functions
def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    return pwd_context.hash(password)

def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        token = credentials.credentials
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        email: str = payload.get("sub")
        if email is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
    
    user = await db.users.find_one({"email": email}, {"_id": 0})
    if user is None:
        raise credentials_exception
    return User(**user)

# Auth routes
@api_router.post("/auth/signup", response_model=Token)
async def signup(user_data: UserCreate):
    existing_user = await db.users.find_one({"email": user_data.email})
    if existing_user:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    user_dict = {
        "id": str(datetime.now(timezone.utc).timestamp()),
        "email": user_data.email,
        "name": user_data.name,
        "password": get_password_hash(user_data.password),
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.users.insert_one(user_dict)
    
    access_token = create_access_token(data={"sub": user_data.email})
    user = User(id=user_dict["id"], email=user_dict["email"], name=user_dict["name"])
    
    return Token(access_token=access_token, token_type="bearer", user=user)

@api_router.post("/auth/login", response_model=Token)
async def login(login_data: UserLogin):
    user = await db.users.find_one({"email": login_data.email})
    if not user or not verify_password(login_data.password, user["password"]):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    
    access_token = create_access_token(data={"sub": login_data.email})
    user_obj = User(id=user["id"], email=user["email"], name=user["name"])
    
    return Token(access_token=access_token, token_type="bearer", user=user_obj)

@api_router.get("/auth/me", response_model=User)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user

# Restaurant routes
@api_router.get("/restaurants", response_model=List[Restaurant])
async def get_restaurants(city: Optional[str] = None, cuisine: Optional[str] = None):
    query = {}
    if city:
        query["city"] = {"$regex": city, "$options": "i"}
    if cuisine:
        query["cuisine"] = {"$regex": cuisine, "$options": "i"}
    
    restaurants = await db.restaurants.find(query, {"_id": 0}).to_list(100)
    return restaurants

@api_router.get("/restaurants/{restaurant_id}", response_model=Restaurant)
async def get_restaurant(restaurant_id: str):
    restaurant = await db.restaurants.find_one({"id": restaurant_id}, {"_id": 0})
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    return restaurant

@api_router.post("/restaurants/{restaurant_id}/vote")
async def vote_restaurant(restaurant_id: str, vote: VoteCreate, current_user: User = Depends(get_current_user)):
    restaurant = await db.restaurants.find_one({"id": restaurant_id})
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    
    existing_vote = await db.votes.find_one({
        "restaurant_id": restaurant_id,
        "user_id": current_user.id
    })
    
    if existing_vote:
        old_vote = existing_vote["vote_type"]
        if old_vote == vote.vote_type:
            await db.votes.delete_one({"_id": existing_vote["_id"]})
            update = {"upvotes": -1} if vote.vote_type == "upvote" else {"downvotes": -1}
            await db.restaurants.update_one({"id": restaurant_id}, {"$inc": update})
            return {"message": "Vote removed"}
        else:
            await db.votes.update_one(
                {"_id": existing_vote["_id"]},
                {"$set": {"vote_type": vote.vote_type}}
            )
            if vote.vote_type == "upvote":
                await db.restaurants.update_one(
                    {"id": restaurant_id},
                    {"$inc": {"upvotes": 1, "downvotes": -1}}
                )
            else:
                await db.restaurants.update_one(
                    {"id": restaurant_id},
                    {"$inc": {"downvotes": 1, "upvotes": -1}}
                )
            return {"message": "Vote updated"}
    
    vote_dict = {
        "restaurant_id": restaurant_id,
        "user_id": current_user.id,
        "vote_type": vote.vote_type,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.votes.insert_one(vote_dict)
    
    update = {"upvotes": 1} if vote.vote_type == "upvote" else {"downvotes": 1}
    await db.restaurants.update_one({"id": restaurant_id}, {"$inc": update})
    
    return {"message": "Vote recorded"}

@api_router.get("/restaurants/{restaurant_id}/user-vote")
async def get_user_vote(restaurant_id: str, current_user: User = Depends(get_current_user)):
    vote = await db.votes.find_one({
        "restaurant_id": restaurant_id,
        "user_id": current_user.id
    }, {"_id": 0})
    return {"vote_type": vote["vote_type"] if vote else None}

# Review routes
@api_router.get("/restaurants/{restaurant_id}/reviews", response_model=List[Review])
async def get_reviews(restaurant_id: str):
    reviews = await db.reviews.find({"restaurant_id": restaurant_id}, {"_id": 0}).sort("created_at", -1).to_list(100)
    return reviews

@api_router.post("/restaurants/{restaurant_id}/reviews", response_model=Review)
async def create_review(restaurant_id: str, review_data: ReviewCreate, current_user: User = Depends(get_current_user)):
    restaurant = await db.restaurants.find_one({"id": restaurant_id})
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    
    review_dict = {
        "id": str(datetime.now(timezone.utc).timestamp()),
        "restaurant_id": restaurant_id,
        "user_id": current_user.id,
        "user_name": current_user.name,
        "rating": review_data.rating,
        "comment": review_data.comment,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.reviews.insert_one(review_dict)
    
    return Review(**review_dict)

@api_router.get("/users/me/reviews", response_model=List[Review])
async def get_my_reviews(current_user: User = Depends(get_current_user)):
    reviews = await db.reviews.find({"user_id": current_user.id}, {"_id": 0}).sort("created_at", -1).to_list(100)
    return reviews

app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
async def startup_db():
    await init_mock_data()

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()

async def init_mock_data():
    count = await db.restaurants.count_documents({})
    if count > 0:
        return
    
    mock_restaurants = [
        {
            "id": "1",
            "name": "La Bella Vita",
            "city": "New York",
            "cuisine": "Italian",
            "address": "123 Broadway, New York, NY 10012",
            "description": "Authentic Italian cuisine in the heart of Manhattan",
            "image": "https://images.unsplash.com/photo-1555396273-367ea4eb4db5?w=800",
            "rating": 4.5,
            "price_level": "$$",
            "upvotes": 45,
            "downvotes": 3,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "id": "2",
            "name": "Sushi Paradise",
            "city": "San Francisco",
            "cuisine": "Japanese",
            "address": "456 Market St, San Francisco, CA 94102",
            "description": "Fresh sushi and sashimi crafted by master chefs",
            "image": "https://images.unsplash.com/photo-1579584425555-c3ce17fd4351?w=800",
            "rating": 4.8,
            "price_level": "$$$",
            "upvotes": 78,
            "downvotes": 5,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "id": "3",
            "name": "Taco Fiesta",
            "city": "Los Angeles",
            "cuisine": "Mexican",
            "address": "789 Sunset Blvd, Los Angeles, CA 90028",
            "description": "Vibrant Mexican street food and cocktails",
            "image": "https://images.unsplash.com/photo-1565299585323-38d6b0865b47?w=800",
            "rating": 4.3,
            "price_level": "$",
            "upvotes": 62,
            "downvotes": 8,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "id": "4",
            "name": "Le Petit Bistro",
            "city": "Paris",
            "cuisine": "French",
            "address": "10 Rue de la Paix, 75002 Paris, France",
            "description": "Classic French bistro with modern twists",
            "image": "https://images.unsplash.com/photo-1414235077428-338989a2e8c0?w=800",
            "rating": 4.7,
            "price_level": "$$$",
            "upvotes": 91,
            "downvotes": 2,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "id": "5",
            "name": "Spice Route",
            "city": "London",
            "cuisine": "Indian",
            "address": "25 Brick Lane, London E1 6PU, UK",
            "description": "Aromatic Indian dishes from various regions",
            "image": "https://images.unsplash.com/photo-1585937421612-70a008356fbe?w=800",
            "rating": 4.4,
            "price_level": "$$",
            "upvotes": 55,
            "downvotes": 7,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "id": "6",
            "name": "The Burger Joint",
            "city": "Chicago",
            "cuisine": "American",
            "address": "321 Michigan Ave, Chicago, IL 60601",
            "description": "Gourmet burgers and craft beers",
            "image": "https://images.unsplash.com/photo-1550547660-d9450f859349?w=800",
            "rating": 4.2,
            "price_level": "$$",
            "upvotes": 38,
            "downvotes": 12,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "id": "7",
            "name": "Dragon Wok",
            "city": "New York",
            "cuisine": "Chinese",
            "address": "88 Mott St, New York, NY 10013",
            "description": "Traditional Cantonese cuisine and dim sum",
            "image": "https://images.unsplash.com/photo-1526318896980-cf78c088247c?w=800",
            "rating": 4.6,
            "price_level": "$$",
            "upvotes": 67,
            "downvotes": 4,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "id": "8",
            "name": "Mediterranean Breeze",
            "city": "Miami",
            "cuisine": "Mediterranean",
            "address": "555 Ocean Drive, Miami Beach, FL 33139",
            "description": "Fresh Mediterranean flavors by the beach",
            "image": "https://images.unsplash.com/photo-1544025162-d76694265947?w=800",
            "rating": 4.5,
            "price_level": "$$$",
            "upvotes": 72,
            "downvotes": 6,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "id": "9",
            "name": "Seoul Kitchen",
            "city": "Los Angeles",
            "cuisine": "Korean",
            "address": "456 W 6th St, Los Angeles, CA 90014",
            "description": "Modern Korean BBQ and traditional dishes",
            "image": "https://images.unsplash.com/photo-1580828343064-fde4fc206bc6?w=800",
            "rating": 4.7,
            "price_level": "$$",
            "upvotes": 83,
            "downvotes": 3,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "id": "10",
            "name": "Pasta Perfection",
            "city": "Boston",
            "cuisine": "Italian",
            "address": "200 Hanover St, Boston, MA 02113",
            "description": "Handmade pasta in North End's Little Italy",
            "image": "https://images.unsplash.com/photo-1621996346565-e3dbc646d9a9?w=800",
            "rating": 4.6,
            "price_level": "$$",
            "upvotes": 59,
            "downvotes": 5,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "id": "11",
            "name": "Thai Orchid",
            "city": "San Francisco",
            "cuisine": "Thai",
            "address": "789 Geary St, San Francisco, CA 94109",
            "description": "Authentic Thai curries and street food",
            "image": "https://images.unsplash.com/photo-1559314809-0d155014e29e?w=800",
            "rating": 4.4,
            "price_level": "$",
            "upvotes": 48,
            "downvotes": 9,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "id": "12",
            "name": "Steakhouse Prime",
            "city": "New York",
            "cuisine": "Steakhouse",
            "address": "301 Park Ave, New York, NY 10022",
            "description": "Premium cuts and fine wines",
            "image": "https://images.unsplash.com/photo-1600891964092-4316c288032e?w=800",
            "rating": 4.8,
            "price_level": "$$$$",
            "upvotes": 95,
            "downvotes": 2,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
    ]
    
    await db.restaurants.insert_many(mock_restaurants)
    logger.info(f"Initialized {len(mock_restaurants)} mock restaurants")