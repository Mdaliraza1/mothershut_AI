"""
Menu data and voice-assistance course mapping (single source of truth).
Course flow: starter → main (+ sides, drinks) → dessert → bill.
"""
# Map each menu category to course for voice/suggestions.
CATEGORY_TO_COURSE = {
    # starter
    "Chutney & Papad": "starter",
    "Starters Veg": "starter",
    "Starters Chicken": "starter",
    "Starters Fish": "starter",
    "Starters Mutton": "starter",
    "Soups": "starter",
    "Chaat": "starter",
    # main
    "Main Course Veg": "main",
    "Main Course Chicken": "main",
    "Main Course Fish": "main",
    "Main Course Mutton": "main",
    "Dal & Tadka": "main",
    "Pasta": "main",
    "Burger": "main",
    "Pizza": "main",
    "Thali & Bhog": "main",
    "Sandwich & Rolls": "main",
    # side
    "Breads": "side",
    "Rice & Noodles": "side",
    # drink
    "Cold Beverages": "drink",
    "Hot Beverages": "drink",
    "Lassi & Specials": "drink",
    # dessert
    "Desserts": "dessert",
    "Ice Cream & Sundae": "dessert",
    "Special Desserts": "dessert",
    "Bakery Pastry & Chocolate": "dessert",
    "Budget Cakes": "dessert",
    "Breakfast": "Breakfast",
}

MENU = {

# ===============================
# STARTERS
# ===============================

"Starters Veg": {
    "Chhana Kavasur Chop (6 pcs)": {"price": 210, "stock": 50, "type": "veg"},
    "Mochar Chop (6 pcs)": {"price": 210, "stock": 50, "type": "veg"},
    "Tandoori Mushroom": {"price": 240, "stock": 40, "type": "veg"},
    "Methi Makai Seekh": {"price": 200, "stock": 40, "type": "veg"},
    "Honey Black Pepper Crispy Potato": {"price": 150, "stock": 60, "type": "veg"},
    "Paneer Tikka": {"price": 210, "stock": 60, "type": "veg"},
    "French Fries": {"price": 120, "stock": 80, "type": "veg"},
    "Crispy Honey Mushroom": {"price": 220, "stock": 50, "type": "veg"},
    "Mexican Nachos": {"price": 160, "stock": 40, "type": "veg"},
    "Crackling Corn": {"price": 180, "stock": 50, "type": "veg"}
},

"Starters Chicken": {
    "Chicken Lollipop (6 pcs)": {"price": 235, "stock": 50, "type": "nonveg"},
    "Chicken Tikka (6 pcs)": {"price": 240, "stock": 50, "type": "nonveg"},
    "Chicken Seekh Kebab (8 pcs)": {"price": 360, "stock": 40, "type": "nonveg"},
    "Crispy Chicken Drumstick": {"price": 190, "stock": 40, "type": "nonveg"},
    "Chilli Chicken Dry": {"price": 145, "stock": 60, "type": "nonveg"},
    "Thai Chicken Tikka (6 pcs)": {"price": 330, "stock": 40, "type": "nonveg"},
    "Harissa Chicken Skewer": {"price": 330, "stock": 40, "type": "nonveg"},
    "Murghi Poti Bhaja Kebab": {"price": 280, "stock": 40, "type": "nonveg"},
    "Panch Phoron Murghi Fry": {"price": 280, "stock": 40, "type": "nonveg"}
},

"Starters Fish": {
    "Fish Finger (4 pcs)": {"price": 585, "stock": 25, "type": "nonveg"},
    "Fish Cutlet": {"price": 70, "stock": 60, "type": "nonveg"},
    "Fish Fry": {"price": 70, "stock": 60, "type": "nonveg"},
    "Garlic Pepper Fish": {"price": 370, "stock": 40, "type": "nonveg"},
    "Chilli Fish Dry": {"price": 155, "stock": 50, "type": "nonveg"},
    "Boneless Fish Cutlet": {"price": 585, "stock": 30, "type": "nonveg"},
    "Chilli Crab": {"price": 495, "stock": 20, "type": "nonveg"},
    "Chingri Cutlet (2 pcs)": {"price": 330, "stock": 30, "type": "nonveg"},
    "Honey Glazed Fresh Chilli Prawn": {"price": 595, "stock": 20, "type": "nonveg"}
},

"Starters Mutton": {
    "Mutton Seekh Kebab (6 pcs)": {"price": 450, "stock": 30, "type": "nonveg"},
    "Mutton Chelo Kebab": {"price": 480, "stock": 25, "type": "nonveg"}
},


# ===============================
# SOUPS
# ===============================

"Soups": {
    "Clear Soup": {"price": 55, "stock": 60},
    "Hot & Sour Soup": {"price": 90, "stock": 50},
    "Manchow Soup": {"price": 95, "stock": 50},
    "Lemon Coriander Soup": {"price": 120, "stock": 45},
    "Cream of Spinach Soup": {"price": 120, "stock": 45},
    "Sweet Corn Soup": {"price": 120, "stock": 50},
    "Tom Kha Soup": {"price": 180, "stock": 40}
},


# ===============================
# BREAKFAST
# ===============================

"Breakfast": {
    "Plain Dosa": {"price": 75, "stock": 60, "available_time": "07:00-11:00"},
    "Masala Dosa": {"price": 80, "stock": 60, "available_time": "07:00-11:00"},
    "Butter Masala Dosa": {"price": 90, "stock": 50, "available_time": "07:00-11:00"},
    "Open Dosa": {"price": 160, "stock": 40, "available_time": "07:00-11:00"},
    "Thatte Idli": {"price": 90, "stock": 50, "available_time": "07:00-11:00"},
    "Plain Appam": {"price": 40, "stock": 70, "available_time": "07:00-11:00"},
    "Cheese Flat Appam": {"price": 80, "stock": 50, "available_time": "07:00-11:00"}
},


# ===============================
# MAIN COURSE
# ===============================

"Main Course Veg": {
    "Paneer Butter Masala": {"price": 175, "stock": 50, "type": "veg"},
    "Paneer Makhani": {"price": 180, "stock": 50, "type": "veg"},
    "Mixed Veg": {"price": 170, "stock": 50, "type": "veg"},
    "Chana Masala": {"price": 180, "stock": 50, "type": "veg"},
     "Paneer Chettinad": {"price": 250, "stock": 40, "type": "veg"},
    "Mixed Vegetable Chettinad": {"price": 240, "stock": 40, "type": "veg"},
    "Karai Shuti Dhoka (4 pcs)": {"price": 240, "stock": 40, "type": "veg"},
    "Mochar Ghonto": {"price": 240, "stock": 40, "type": "veg"},
    "Narkel Diye Lau Ghonto": {"price": 240, "stock": 40, "type": "veg"},
    "Potol Sorshe Narkel": {"price": 240, "stock": 40, "type": "veg"},
    "Rajbarir Chhanar Dalna": {"price": 240, "stock": 40, "type": "veg"},
    "Dodosh Shukto": {"price": 240, "stock": 40, "type": "veg"},
    "Aloo Hing Posto": {"price": 240, "stock": 40, "type": "veg"},
    "Reshmi Makai Hara Bhara": {"price": 240, "stock": 40, "type": "veg"},
    "Methi Matar Malai": {"price": 240, "stock": 40, "type": "veg"},
    "Exotic Veg Choice Sauce": {"price": 260, "stock": 40, "type": "veg"},
    "Kadai Paneer Kali Mirch": {"price": 240, "stock": 45, "type": "veg"},
    "Baby Corn Mushroom Broccoli Style": {"price": 240, "stock": 40, "type": "veg"},
    "Corn & Paneer in Hot Garlic Sauce": {"price": 240, "stock": 45, "type": "veg"},
    "Mushroom Do Pyaza": {"price": 240, "stock": 45, "type": "veg"},
    "Aam Kasundi Bhendi": {"price": 240, "stock": 40, "type": "veg"}
},

"Main Course Chicken": {
    "Chicken Chap Half": {"price": 330, "stock": 40, "type": "nonveg"},
    "Chicken Chap Full": {"price": 645, "stock": 30, "type": "nonveg"},
    "Chilli Chicken Gravy": {"price": 145, "stock": 55, "type": "nonveg"},
    "Hot Garlic Chicken": {"price": 165, "stock": 50, "type": "nonveg"},
    "Chicken Bharta": {"price": 260, "stock": 40, "type": "nonveg"}
},

"Main Course Fish": {
    
   
    # Pomfret
    "Pomfret Masala": {"price": 875, "stock": 15, "type": "nonveg"},
    "Pomfret Sorishe Bata": {"price": 880, "stock": 15, "type": "nonveg"},
    "Aleppy Pomfret Curry": {"price": 860, "stock": 15, "type": "nonveg"},
    "Pomfret Aam Kasundi / Komola Curry": {"price": 895, "stock": 15, "type": "nonveg"},

    # Bhetki
    "Whole Bhetki Masala": {"price": 575, "stock": 20, "type": "nonveg"},
    "Whole Bhetki Tomato Jhal": {"price": 575, "stock": 20, "type": "nonveg"},
    "Whole Bhetki Aam Kasundi / Sorshe Jhal": {"price": 610, "stock": 20, "type": "nonveg"},

    # Chingri
    "Chingri Malai Curry (100g)": {"price": 230, "stock": 35, "type": "nonveg"},
    "Chingri Sorshe Bhapa": {"price": 360, "stock": 25, "type": "nonveg"},
    "Kancha Lanka Chingri": {"price": 400, "stock": 25, "type": "nonveg"},
    "Prawn Choice of Sauce": {"price": 595, "stock": 20, "type": "nonveg"},
    "Royalae Padu": {"price": 360, "stock": 25, "type": "nonveg"},
    "Malabar Prawn": {"price": 360, "stock": 25, "type": "nonveg"},

    # Crab
    "Crab Masala Whole": {"price": 495, "stock": 20, "type": "nonveg"},
    "Kanra Aam Kasundi Whole": {"price": 545, "stock": 18, "type": "nonveg"},

    # Pabda
    "Pabda Tomato Jhal": {"price": 230, "stock": 35, "type": "nonveg"},
    "Pabda Lanka Achar": {"price": 230, "stock": 35, "type": "nonveg"},
    "Pabda Tel Jhol": {"price": 200, "stock": 40, "type": "nonveg"},
    "Pabda Sorse Bata": {"price": 200, "stock": 40, "type": "nonveg"},

    # Ilish
    "Ilish Macher Matha Diye Kochu Shaag": {"price": 210, "stock": 30, "type": "nonveg"},
    "Ilish Kalo Jeere Begun Diye Jhol": {"price": 440, "stock": 20, "type": "nonveg"},
    "Ilish Paturi": {"price": 470, "stock": 20, "type": "nonveg"},
    "Ilish Bhapa": {"price": 440, "stock": 20, "type": "nonveg"},
},

"Main Course Mutton": {
    "Mutton Keema Masala": {"price": 300, "stock": 35, "type": "nonveg"},
    "Champaran Mutton": {"price": 495, "stock": 25, "type": "nonveg"},
    "Kosha Mangsho Special": {"price": 495, "stock": 25, "type": "nonveg"}
},


# ===============================
# RICE & BREADS
# ===============================

"Rice & Noodles": {
    "Steamed Rice": {"price": 65, "stock": 80, "type": "veg"},
    "Jeera Rice": {"price": 95, "stock": 60, "type": "veg"},
    "Fried Rice Veg": {"price": 105, "stock": 50, "type": "veg"},
    "Fried Rice Chicken": {"price": 140, "stock": 45, "type": "nonveg"},
    "Hakka Noodles Veg": {"price": 95, "stock": 55, "type": "veg"},
    "Hakka Noodles Chicken": {"price": 130, "stock": 45, "type": "nonveg"},
     "Chingri Morich Polao": {"price": 180, "stock": 35, "type": "nonveg"},
    "Thai Rice Veg": {"price": 210, "stock": 40, "type": "veg"},
    "Thai Rice Egg": {"price": 220, "stock": 40, "type": "nonveg"},
    "Thai Rice Chicken": {"price": 295, "stock": 35, "type": "nonveg"},

    "Chilli Garlic Noodles Veg": {"price": 175, "stock": 45, "type": "veg"},
    "Chilli Garlic Noodles Chicken": {"price": 245, "stock": 40, "type": "nonveg"},

    "Cantonese Noodles Veg": {"price": 175, "stock": 45, "type": "veg"},
    "Singapore Noodles Veg": {"price": 200, "stock": 40, "type": "veg"},
    "American Chopsuey Veg": {"price": 190, "stock": 45, "type": "veg"},
    "American Chopsuey Chicken": {"price": 250, "stock": 40, "type": "nonveg"}
},

"Breads": {
    "Plain Naan": {"price": 35, "stock": 80, "type": "veg"},
    "Butter Naan": {"price": 40, "stock": 80, "type": "veg"},
    "Garlic Naan": {"price": 50, "stock": 70, "type": "veg"},
    "Tandoori Roti": {"price": 20, "stock": 100, "type": "veg"},
      "Olive Jalapeno Pickle Naan": {"price": 90, "stock": 50, "type": "veg"},
    "Ghee Lanka Naan": {"price": 70, "stock": 60, "type": "veg"},
    "Ghee Lebu Lanka Naan": {"price": 70, "stock": 60, "type": "veg"},
    "Mysore Naan": {"price": 60, "stock": 65, "type": "veg"},
    "Cheese Naan": {"price": 70, "stock": 60, "type": "veg"},

    "Butter Roti": {"price": 25, "stock": 90, "type": "veg"},
    "Mysore Roti": {"price": 40, "stock": 60, "type": "veg"},

    "Laccha Paratha": {"price": 60, "stock": 60, "type": "veg"},
    "Aloo Paratha": {"price": 50, "stock": 65, "type": "veg"},
    "Paneer Paratha": {"price": 65, "stock": 55, "type": "veg"},
    "Chicken Keema Paratha": {"price": 70, "stock": 50, "type": "nonveg"},
    "Kulcha Paneer": {"price": 65, "stock": 55, "type": "veg"},
    "Kulcha Chicken Keema": {"price": 70, "stock": 50, "type": "nonveg"}
},

# ===============================
# BEVERAGES
# ===============================

"Cold Beverages": {
    "Ocean Breeze": {"price": 165, "stock": 50},
    "White Angel": {"price": 210, "stock": 45},
    "The Mermaid": {"price": 165, "stock": 50},
    "Watermelon Mojito": {"price": 160, "stock": 55},
    "Oreo Milkshake": {"price": 175, "stock": 50},
    "Cold Coffee": {"price": 110, "stock": 80},
    "Fresh Lime Soda": {"price": 90, "stock": 80}
},

"Hot Beverages": {
    "Masala Tea": {"price": 25, "stock": 100},
    "Black Tea": {"price": 25, "stock": 100},
    "Coffee": {"price": 45, "stock": 80}
},

"Lassi & Specials": {
    "Dahi Lassi": {"price": 90, "stock": 60},
    "Mango Lassi": {"price": 105, "stock": 55},
    "Shahi Badam Kesar Lassi": {"price": 140, "stock": 45}
},


"Dal & Tadka": {

    "Punjabi Veg Tadka": {"price": 120, "stock": 55, "type": "veg"},
    "Punjabi Egg Tadka": {"price": 130, "stock": 50, "type": "nonveg"},
    "Punjabi Chicken Tadka": {"price": 150, "stock": 45, "type": "nonveg"},
    "Punjabi Egg Chicken Tadka": {"price": 165, "stock": 45, "type": "nonveg"},
    "Punjabi Mutton Keema Tadka": {"price": 200, "stock": 35, "type": "nonveg"},

    "Dal Makhani": {"price": 140, "stock": 60, "type": "veg"},
    "Bhaja Muger Dal": {"price": 50, "stock": 80, "type": "veg"},
    "Kaju Kismis Mug Dal": {"price": 140, "stock": 50, "type": "veg"},
    "Macher Matha Dal": {"price": 180, "stock": 35, "type": "nonveg"},
    "Chingri Diye Sona Mug Dal": {"price": 240, "stock": 30, "type": "nonveg"},

    "Plain Doi": {"price": 50, "stock": 70, "type": "veg"},
    "Bund Raita": {"price": 50, "stock": 65, "type": "veg"},
    "Mixed Raita": {"price": 55, "stock": 60, "type": "veg"}
},

"Sandwich & Rolls": {

    "Grilled Cheese American Corn Sandwich": {"price": 50, "stock": 55, "type": "veg"},
    "Cheese Corn Club Sandwich": {"price": 75, "stock": 50, "type": "veg"},
    "Tandoori Chicken Sandwich": {"price": 60, "stock": 50, "type": "nonveg"},
    "Tandoori Chicken Club Sandwich": {"price": 95, "stock": 45, "type": "nonveg"},

    "Laccha Paneer Tikka Roll": {
        "price": 70,
        "stock": 50,
        "type": "veg",
        "available_time": "16:00-19:30"
    },
    "Laccha Double Egg Roll": {
        "price": 60,
        "stock": 55,
        "type": "nonveg",
        "available_time": "16:00-19:30"
    },
    "Laccha Egg Chicken Roll": {
        "price": 85,
        "stock": 50,
        "type": "nonveg",
        "available_time": "16:00-19:30"
    },
    "Laccha Tandoori Murgh Tikka Roll": {
        "price": 75,
        "stock": 50,
        "type": "nonveg",
        "available_time": "16:00-19:30"
    }
},

# =====================================================
# CHAAT
# =====================================================

"Chaat": {
    "Dahi Papri Chaat": {"price": 70, "stock": 55, "type": "veg"},
    "Gujiya Dahi Vada": {"price": 50, "stock": 60, "type": "veg"},
    "Baked Veg Samosa": {"price": 15, "stock": 80, "type": "veg"},
    "Samosa Chaat": {"price": 40, "stock": 60, "type": "veg"},
    "Khasta Kachori": {"price": 15, "stock": 80, "type": "veg"},
    "Kachori Chaat": {"price": 70, "stock": 55, "type": "veg"}
},

# =====================================================
# PASTA
# =====================================================

"Pasta": {
    "Spaghetti Olio Veg": {"price": 230, "stock": 45, "type": "veg"},
    "Spaghetti Olio Chicken": {"price": 260, "stock": 40, "type": "nonveg"},
    "Penne Pasta Red Sauce Veg": {"price": 220, "stock": 45, "type": "veg"},
    "Penne Pasta Red Sauce Chicken": {"price": 250, "stock": 40, "type": "nonveg"}
},


# =====================================================
# BURGER
# =====================================================

"Burger": {
    "Cheesy Crunchy Veg Burger": {"price": 85, "stock": 55, "type": "veg"},
    "Longer Crispy Chicken Burger": {"price": 75, "stock": 55, "type": "nonveg"},
    "Cheesy Chicken Burger": {"price": 95, "stock": 50, "type": "nonveg"},
    "Mexican Chicken Patty Burger": {"price": 100, "stock": 50, "type": "nonveg"},
    "Mexican Chicken Salad Burger": {"price": 100, "stock": 50, "type": "nonveg"},
    "Chicken Patty Burger Thousand Island": {"price": 100, "stock": 50, "type": "nonveg"}
},


# =====================================================
# PIZZA
# =====================================================

"Pizza": {
    "Veg Onion Pizza Medium": {"price": 140, "stock": 45, "type": "veg"},
    "Veg Onion Pizza Family": {"price": 280, "stock": 35, "type": "veg"},
    "Malai Paneer Pizza Medium": {"price": 195, "stock": 40, "type": "veg"},
    "Malai Paneer Pizza Family": {"price": 390, "stock": 30, "type": "veg"},
    "Chicken Kebab Pizza Medium": {"price": 300, "stock": 35, "type": "nonveg"},
    "Chicken Kebab Pizza Family": {"price": 600, "stock": 25, "type": "nonveg"},
    "BBQ Chicken Pizza Medium": {"price": 230, "stock": 40, "type": "nonveg"},
    "BBQ Chicken Pizza Family": {"price": 460, "stock": 28, "type": "nonveg"},
    "Chicken Deep Dish Pizza": {"price": 340, "stock": 30, "type": "nonveg"}
},


# =====================================================
# CHUTNEY & PAPAD
# =====================================================

"Chutney & Papad": {
    "Kancha Aamer Chutney": {"price": 60, "stock": 60},
    "Chutney of the Day": {"price": 15, "stock": 80},
    "Papad": {"price": 10, "stock": 100}
},


# =====================================================
# DESSERTS (single category for voice/suggestions)
# =====================================================

"Desserts": {
    "Rasgulla": {"price": 10, "stock": 80},
    "Gulab Jamun": {"price": 15, "stock": 80},
    "Rasmalai": {"price": 40, "stock": 50},
    "Kala Jamun": {"price": 12, "stock": 70},
    "Langcha": {"price": 15, "stock": 65},
    "Keshari Bhog": {"price": 15, "stock": 60},
    "Baked Rasgulla": {"price": 30, "stock": 55},
    "Doi Bhapa": {"price": 50, "stock": 50},
    "Sweet": {"price": 25, "stock": 60},
    "Aam Doi": {"price": 30, "stock": 55},
    "Gajar Halwa": {"price": 50, "stock": 45},
    "Paan Custard": {"price": 40, "stock": 50},
    "Mango Panna Cotta": {"price": 50, "stock": 45},
    "Blueberry Panna Cotta": {"price": 50, "stock": 45}
},

# =========================================================
# THALI / BHOG (Time based lunch combos)
# =========================================================

"Thali & Bhog": {

    "Mayer Bari Aadorer Bhog Veg": {
        "price": 495,
        "stock": 30,
        "type": "veg",
        "available_time": "11:00-16:00"
    },

    "Padmapatar Bhog": {
        "price": 250,
        "stock": 40,
        "type": "veg",
        "available_time": "11:00-16:00"
    },

    "Mayer Bari Moha Bhog": {
        "price": 160,
        "stock": 45,
        "type": "veg",
        "available_time": "11:00-16:00"
    },

    "Polao Murir Mangsho Bhog": {
        "price": 240,
        "stock": 35,
        "type": "nonveg",
        "available_time": "11:00-16:00"
    },

    "Polao Khasir Mangsho Bhog": {
        "price": 275,
        "stock": 30,
        "type": "nonveg",
        "available_time": "11:00-16:00"
    },

    "Polao Murir Mangsho Moha Bhog": {
        "price": 315,
        "stock": 28,
        "type": "nonveg",
        "available_time": "11:00-16:00"
    },

    "Polao Khasir Mangsho Moha Bhog": {
        "price": 350,
        "stock": 25,
        "type": "nonveg",
        "available_time": "11:00-16:00"
    }
},


# =========================================================
# MOTHER'S BAKERY – PASTRY & CHOCOLATE
# =========================================================

"Bakery Pastry & Chocolate": {

    "Paka Aamer Pastry": {"price": 30, "stock": 50},
    "Nolen Gurer Pastry": {"price": 30, "stock": 50},
    "Rum Ball Chocolate Pastry": {"price": 40, "stock": 45},
    "Chocolate Doughnut": {"price": 25, "stock": 60},
    "Chocolate Pastry": {"price": 30, "stock": 55},
    "Butterscotch Pastry": {"price": 30, "stock": 55},
    "Red Velvet Pastry": {"price": 55, "stock": 40},
    "Black Forest Pastry": {"price": 45, "stock": 45},

    "Handmade Almond Chocolate": {"price": 20, "stock": 60},
    "Crunchy Hazelnut Chocolate": {"price": 20, "stock": 60},
    "Coffee Almond Chocolate": {"price": 18, "stock": 65},
    "Mendiant Chocolate": {"price": 12, "stock": 70},
    "Chocolate Fudge Nuts": {"price": 16, "stock": 55},
    "Caramel Chocolate": {"price": 8, "stock": 80},
    "Orange Chocolate": {"price": 10, "stock": 75},
    "Mango Chilli Chocolate": {"price": 15, "stock": 60},
    "Gulkand Chocolate": {"price": 15, "stock": 60}
},


# =========================================================
# BUDGET CAKES
# =========================================================

"Budget Cakes": {

    "Red Velvet Cake 450g": {"price": 300, "stock": 25},
    "Chocolate Cake 350g": {"price": 250, "stock": 30},
    "Chocolate Cake 450g": {"price": 300, "stock": 25},
    "Chocolate Cake 600g": {"price": 380, "stock": 20},

    "Mango Cake 450g": {"price": 300, "stock": 25},
    "Butterscotch Cake 350g": {"price": 240, "stock": 28},
    "Butterscotch Cake 600g": {"price": 295, "stock": 22},

    "Pineapple Cake 450g": {"price": 300, "stock": 25},
    "Black Forest Cake 350g": {"price": 285, "stock": 25},
    "Black Forest Cake 600g": {"price": 400, "stock": 18},

    "Birthday Candle": {"price": 20, "stock": 100}
},


# =========================================================
# ICE CREAM & SUNDAE
# =========================================================

"Ice Cream & Sundae": {

    "Kesar Pesta Kulfi": {"price": 70, "stock": 50},
    "Coconut Kulfi": {"price": 70, "stock": 50},
    "Mango Sundae": {"price": 50, "stock": 55},
    "Chocolate Sundae": {"price": 55, "stock": 55},
    "Brownie Sundae": {"price": 60, "stock": 45},
    "Royal Falooda": {"price": 215, "stock": 30},
    "Brownie with Ice Cream Normal": {"price": 130, "stock": 40},
    "Brownie with Ice Cream Sizzling": {"price": 180, "stock": 35},
    "Tutti Frutti Sundae": {"price": 90, "stock": 45},

    "Crunchy Orange Ice Cream": {"price": 95, "stock": 45},
    "Berry & Cookie Ice Cream": {"price": 95, "stock": 45},
    "French Fiesta 1 Scoop": {"price": 130, "stock": 40},
    "French Fiesta 2 Scoop": {"price": 250, "stock": 35}
},


# =========================================================
# BINGSU / SPECIAL DESSERTS
# =========================================================

"Special Desserts": {

    "Pink Velvet Bingsu": {"price": 190, "stock": 35},
    "Cotton Candy Bingsu": {"price": 190, "stock": 35},
    "Blueberry Bingsu with Popping Bob": {"price": 190, "stock": 35},
    "Red Current Hungarian Kurtos": {"price": 240, "stock": 30},
    "Choco Nutty Hungarian Kurtos": {"price": 240, "stock": 30}
},

}
