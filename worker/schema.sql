-- 課程評價資料表（Cloudflare D1）
-- 不存信箱或姓名：user_hash = SHA-256(REVIEW_SALT + Google 帳號 ID)，只用來確保一人一課一評。
CREATE TABLE IF NOT EXISTS reviews (
  user_hash   TEXT    NOT NULL,
  course_code TEXT    NOT NULL,
  teacher     TEXT    NOT NULL DEFAULT '',
  stars       INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
  workload    TEXT    NOT NULL CHECK (workload   IN ('light', 'medium', 'heavy')),
  grading     TEXT    NOT NULL CHECK (grading    IN ('lenient', 'normal', 'strict')),
  attendance  TEXT    NOT NULL CHECK (attendance IN ('none', 'sometimes', 'always')),
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL,
  PRIMARY KEY (user_hash, course_code, teacher)
);
CREATE INDEX IF NOT EXISTS idx_reviews_course ON reviews (course_code, teacher);

-- 使用者自願儲存的查詢紀錄（科系、貼上的成績、勾選的學程與排課設定）。
-- 一人一筆，內容以 AES-GCM 加密，金鑰由 REVIEW_SALT 與 Firebase 使用者 ID 推導，資料庫外流也讀不到內容。
CREATE TABLE IF NOT EXISTS records (
  user_hash  TEXT    PRIMARY KEY,
  iv         TEXT    NOT NULL,
  data       TEXT    NOT NULL,
  updated_at INTEGER NOT NULL
);
