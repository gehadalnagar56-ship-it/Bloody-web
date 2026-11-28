
PRAGMA foreign_keys = ON;

-- 1. Banks Table
CREATE TABLE Banks (
    bank_id INTEGER PRIMARY KEY AUTOINCREMENT,
    bank_name TEXT NOT NULL,
    city TEXT NOT NULL,
    address TEXT
);

-- 2. Hospitals Table
CREATE TABLE Hospitals (
    hospital_id INTEGER PRIMARY KEY AUTOINCREMENT,
    hospital_name TEXT NOT NULL,
    city TEXT NOT NULL,
    address TEXT
);

-- 3. Blood_Types Table
CREATE TABLE Blood_Types (
    type_id INTEGER PRIMARY KEY AUTOINCREMENT,
    type_name TEXT NOT NULL UNIQUE
);

-- 4. Donors Table
CREATE TABLE Donors (
    donor_id INTEGER PRIMARY KEY AUTOINCREMENT,
    donor_name TEXT NOT NULL,
    phone TEXT
);
INSERT INTO Blood_Types (type_name)
VALUES
    ('A+'),
    ('A-'),
    ('B+'),
    ('B-'),
    ('AB+'),
    ('AB-'),
    ('O+'),
    ('O-');


-- 5. Users Table
CREATE TABLE Users (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,

    bank_id INTEGER,
    hospital_id INTEGER,

    username VARCHAR(50) NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,

    role TEXT NOT NULL,

    FOREIGN KEY (bank_id) REFERENCES Banks(bank_id),
    FOREIGN KEY (hospital_id) REFERENCES Hospitals(hospital_id),

    CHECK (
        (role = 'Bank_Staff'
         AND bank_id IS NOT NULL
         AND hospital_id IS NULL)

        OR

        (role = 'Hospital_Staff'
         AND bank_id IS NULL
         AND hospital_id IS NOT NULL)

        OR

        (role = 'System_Admin'
         AND bank_id IS NULL
         AND hospital_id IS NULL)
    )
);

-- 6. Inventory Table
CREATE TABLE bank_stock (
    bank_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0,

    PRIMARY KEY (bank_id, type_id),

    FOREIGN KEY (bank_id) REFERENCES Banks(bank_id),
    FOREIGN KEY (type_id) REFERENCES Blood_Types(type_id),

    CHECK (quantity >= 0)
);

-- 7. Hospital_Inventory Table
CREATE TABLE Hospital_stock (
    hospital_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0,

    PRIMARY KEY (hospital_id, type_id),

    FOREIGN KEY (hospital_id) REFERENCES Hospitals(hospital_id),
    FOREIGN KEY (type_id) REFERENCES Blood_Types(type_id),

    CHECK (quantity >= 0)
);
