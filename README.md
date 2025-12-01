# Costume Constructor - Beta Version

A FastAPI application for managing clothing items, users, and building outfits with full relationship support.

## Features (Beta Version)

- ✅ **Two fully implemented entities**: Clothing and Outfits (with Users for relationships)
- ✅ **Complete CRUD operations** for all entities
- ✅ **PostgreSQL database support** (SQLite for development)
- ✅ **Jinja2 templates** with list, detail, and form views for all entities
- ✅ **Server-side validation** and comprehensive error handling
- ✅ **Relationship support**: Outfits linked to Users and Clothing items
- ✅ **Global error handling** with user-friendly error pages
- ✅ **User-friendly navigation** and styling

## Setup Instructions

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Database Configuration

Create a `.env` file in the project root:

```env
# For PostgreSQL (recommended):
# Both formats work with psycopg3:
DATABASE_URL=postgresql://username:password@localhost:5432/costume_constructor
# or explicitly:
DATABASE_URL=postgresql+psycopg://username:password@localhost:5432/costume_constructor

# For SQLite (default, for development):
DATABASE_URL=sqlite:///./test.db
```

If no `.env` file is provided, the application defaults to SQLite (`sqlite:///./test.db`).

### 3. Run the Application

```bash
uvicorn app.main:app --reload
```

The application will be available at `http://localhost:8000`

### 4. Database Tables

Tables are automatically created on startup. The main entities are:
- `clothes` - Clothing items catalog
- `users` - User accounts (designers)
- `outfits` - Outfit collections
- `outfit_items` - Outfit-clothing relationships (many-to-many)

## Project Structure

```
.
├── app/
│   ├── __init__.py
│   ├── main.py           # FastAPI application with error handlers
│   ├── database.py       # Database configuration
│   ├── models.py         # SQLAlchemy models (Clothing, User, Outfit, OutfitItem)
│   ├── schemas.py        # Pydantic schemas for validation
│   ├── crud.py           # Database operations (CRUD for all entities)
│   └── routers/
│       ├── __init__.py
│       ├── clothes.py    # Clothing routes
│       ├── outfits.py    # Outfit routes
│       └── users.py      # User routes
├── templates/            # Jinja2 templates
│   ├── base.html
│   ├── home.html
│   ├── clothes/
│   │   ├── list.html
│   │   ├── detail.html
│   │   └── form.html
│   ├── outfits/
│   │   ├── list.html
│   │   ├── detail.html
│   │   └── form.html
│   ├── users/
│   │   ├── list.html
│   │   ├── detail.html
│   │   └── form.html
│   └── errors/
│       ├── 404.html
│       └── error.html
├── static/
│   └── styles.css        # CSS styles
└── requirements.txt      # Python dependencies
```

## Usage

### Clothing Management
1. **Clothing Catalog** (`/clothes`) - List all clothing items
2. **Add Garment** (`/clothes/new`) - Create a new clothing item
3. **View Details** (`/clothes/{id}`) - View clothing item details
4. **Edit Garment** (`/clothes/{id}/edit`) - Edit a clothing item
5. **Delete Garment** (`/clothes/{id}/delete`) - Delete a clothing item (POST)

### Outfit Management
1. **Outfits List** (`/outfits`) - List all outfits
2. **Create Outfit** (`/outfits/new`) - Create a new outfit with clothing items
3. **View Outfit** (`/outfits/{id}`) - View outfit details with linked items
4. **Edit Outfit** (`/outfits/{id}/edit`) - Edit an outfit and its items
5. **Delete Outfit** (`/outfits/{id}/delete`) - Delete an outfit (POST)

### User Management
1. **Users List** (`/users`) - List all users
2. **Add User** (`/users/new`) - Create a new user account
3. **View User** (`/users/{id}`) - View user details and their outfits
4. **Edit User** (`/users/{id}/edit`) - Edit a user account
5. **Delete User** (`/users/{id}/delete`) - Delete a user (POST)

## Validation

### Clothing Validation
- Name: 2-120 characters, required
- Category: Required, must be one of: top, bottom, shoes, accessory, outerwear, hats
- Color: Optional, max 50 characters
- Size: Optional, max 40 characters
- Description: Optional, max 600 characters
- Image URL: Optional, must be a valid HTTP/HTTPS URL if provided

### Outfit Validation
- Name: 2-120 characters, required
- User ID: Required, must reference an existing user
- Occasion: Optional, max 120 characters
- Notes: Optional, max 600 characters
- Clothing IDs: Optional list of clothing item IDs

### User Validation
- Full Name: 2-255 characters, required
- Email: 3-255 characters, required, must be unique

## Relationships

The application supports the following relationships:
- **User → Outfits**: One user can have many outfits (one-to-many)
- **Outfit → Clothing**: One outfit can contain many clothing items (many-to-many via `outfit_items`)
- **Clothing → Outfits**: One clothing item can be used in many outfits (many-to-many)

## Error Handling

The application includes comprehensive error handling:
- **404 Not Found**: Custom error page for missing resources
- **422 Validation Errors**: Form validation errors displayed inline
- **500 Server Errors**: Graceful error handling with user-friendly messages
- All errors are handled gracefully without server crashes

## Database Relationships

When you delete:
- **A User**: All their outfits are automatically deleted (cascade)
- **An Outfit**: All outfit-clothing relationships are automatically deleted (cascade)
- **A Clothing Item**: All outfit-clothing relationships are automatically deleted (cascade)

## Notes

This is the beta version with full CRUD operations for multiple entities and relationship support. Future features may include:
- User authentication and authorization
- Image upload functionality
- Advanced search and filtering
- Outfit sharing and collaboration

