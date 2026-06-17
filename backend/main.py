from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List
import sqlite3
import datetime
import os

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DB_DIR = "/app/data"
DB_PATH = os.path.join(DB_DIR, "dlearner.db")

# Fallback for local run outside Docker
if not os.path.exists(DB_DIR):
    DB_PATH = "dlearner.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS words (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            danish_word TEXT NOT NULL,
            translation TEXT NOT NULL,
            interval INTEGER DEFAULT 0,
            repetition INTEGER DEFAULT 0,
            ease_factor REAL DEFAULT 2.5,
            next_review_date TEXT NOT NULL
        )
    ''')
    conn.commit()
    conn.close()

init_db()

# Models
class WordCreate(BaseModel):
    danish_word: str
    translation: str

class Word(BaseModel):
    id: int
    danish_word: str
    translation: str
    interval: int
    repetition: int
    ease_factor: float
    next_review_date: str

class ReviewInput(BaseModel):
    quality: int

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

# Endpoints
@app.get("/words/today", response_model=List[Word])
def get_words_today():
    conn = get_db_connection()
    cursor = conn.cursor()
    today_str = datetime.date.today().isoformat()
    cursor.execute("SELECT * FROM words WHERE next_review_date <= ?", (today_str,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

@app.post("/words", response_model=Word)
def add_word(word: WordCreate):
    conn = get_db_connection()
    cursor = conn.cursor()
    today_str = datetime.date.today().isoformat()
    cursor.execute('''
        INSERT INTO words (danish_word, translation, next_review_date)
        VALUES (?, ?, ?)
    ''', (word.danish_word, word.translation, today_str))
    word_id = cursor.lastrowid
    conn.commit()
    
    cursor.execute("SELECT * FROM words WHERE id = ?", (word_id,))
    new_word = cursor.fetchone()
    conn.close()
    return dict(new_word)

@app.put("/words/{word_id}/review", response_model=Word)
def review_word(word_id: int, review: ReviewInput):
    if review.quality < 1 or review.quality > 4:
        raise HTTPException(status_code=400, detail="Quality must be between 1 and 4")
        
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM words WHERE id = ?", (word_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Word not found")
        
    word = dict(row)
    
    # Map quality scale 1-4 to SM-2 scale 0-5
    # 1 -> 0 (Complete blackout)
    # 2 -> 3 (Incorrect response, but easy to recall)
    # 3 -> 4 (Correct response after a hesitation)
    # 4 -> 5 (Perfect response)
    sm2_quality = {1: 0, 2: 3, 3: 4, 4: 5}.get(review.quality, 0)
    
    repetition = word['repetition']
    ease_factor = word['ease_factor']
    interval = word['interval']
    
    # SM-2 Algorithm logic
    if sm2_quality < 3:
        repetition = 0
        interval = 1
    else:
        if repetition == 0:
            interval = 1
        elif repetition == 1:
            interval = 6
        else:
            interval = int(interval * ease_factor)
        repetition += 1
        
    ease_factor += (0.1 - (5 - sm2_quality) * (0.08 + (5 - sm2_quality) * 0.02))
    ease_factor = max(1.3, ease_factor)
        
    next_review_date = (datetime.date.today() + datetime.timedelta(days=interval)).isoformat()
    
    cursor.execute('''
        UPDATE words 
        SET interval = ?, repetition = ?, ease_factor = ?, next_review_date = ?
        WHERE id = ?
    ''', (interval, repetition, ease_factor, next_review_date, word_id))
    conn.commit()
    
    cursor.execute("SELECT * FROM words WHERE id = ?", (word_id,))
    updated_word = cursor.fetchone()
    conn.close()
    
    return dict(updated_word)
