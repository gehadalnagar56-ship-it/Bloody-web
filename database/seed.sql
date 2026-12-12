PRAGMA foreign_keys = ON;

INSERT OR IGNORE INTO Blood_Types (type_id, type_name) VALUES
    (1, 'A+'),
    (2, 'A-'),
    (3, 'B+'),
    (4, 'B-'),
    (5, 'AB+'),
    (6, 'AB-'),
    (7, 'O+'),
    (8, 'O-');

INSERT OR IGNORE INTO Banks (bank_id, bank_name, city, address)
VALUES (1, 'Donation Center', 'Not set', NULL);

INSERT OR IGNORE INTO Hospitals (hospital_id, hospital_name, city, address)
VALUES (1, 'Hospital', 'Not set', NULL);
