CREATE TABLE audience_events (day TEXT NOT NULL,event TEXT NOT NULL,article TEXT NOT NULL,visitor TEXT NOT NULL,referrer TEXT NOT NULL,campaign TEXT NOT NULL,source TEXT NOT NULL,medium TEXT NOT NULL);
CREATE INDEX audience_day ON audience_events(day);
