"""
HAZOP Template Generator
Generates Excel and Image templates for Functions, Guidewords, and Hazards

Requirements:
pip install pandas openpyxl pillow

Usage:
python hazop_template_generator.py
"""

import pandas as pd
from PIL import Image, ImageDraw, ImageFont
import os

# Template data
TEMPLATES = {
    'functions': {
        'headers': ['Function ID', 'Function Name'],
        'data': [
            ['F001', 'Control Temperature'],
            ['F002', 'Monitor Pressure'],
            ['F003', 'Regulate Flow'],
            ['F004', 'Maintain Level'],
            ['F005', 'Transfer Material']
        ]
    },
    'guidewords': {
        'headers': ['Guideword ID', 'Guideword Name'],
        'data': [
            ['GW001', 'No'],
            ['GW002', 'More'],
            ['GW003', 'Less'],
            ['GW004', 'As Well As'],
            ['GW005', 'Part Of'],
            ['GW006', 'Reverse'],
            ['GW007', 'Other Than']
        ]
    },
    'hazards': {
        'headers': ['Hazard ID', 'Hazard Name'],
        'data': [
            ['H001', 'Fire'],
            ['H002', 'Explosion'],
            ['H003', 'Toxic Release'],
            ['H004', 'High Pressure'],
            ['H005', 'Equipment Damage']
        ]
    }
}


def generate_excel_template(template_type, output_dir='templates'):
    """Generate Excel template file"""
    os.makedirs(output_dir, exist_ok=True)
    
    template = TEMPLATES[template_type]
    
    # Create DataFrame
    df = pd.DataFrame(template['data'], columns=template['headers'])
    
    # Save to Excel
    filename = os.path.join(output_dir, f'hazop_{template_type}_template.xlsx')
    df.to_excel(filename, index=False, engine='openpyxl')
    
    print(f"✓ Generated: {filename}")
    return filename


def generate_image_template(template_type, output_dir='templates'):
    """Generate image template file with table layout"""
    os.makedirs(output_dir, exist_ok=True)
    
    template = TEMPLATES[template_type]
    
    # Image dimensions
    width = 900
    row_height = 60
    height = (len(template['data']) + 1) * row_height + 80
    
    # Create image with white background
    img = Image.new('RGB', (width, height), 'white')
    draw = ImageDraw.Draw(img)
    
    # Try to use a nice font, fallback to default
    try:
        header_font = ImageFont.truetype('arial.ttf', 24)
        data_font = ImageFont.truetype('arial.ttf', 22)
    except:
        header_font = ImageFont.load_default()
        data_font = ImageFont.load_default()
    
    # Column positions
    col1_x = 60
    col2_x = 450
    start_y = 60
    
    # Draw headers
    draw.text((col1_x, start_y), template['headers'][0], fill='#667eea', font=header_font)
    draw.text((col2_x, start_y), template['headers'][1], fill='#667eea', font=header_font)
    
    # Draw separator line under headers
    draw.line([(40, start_y + 35), (860, start_y + 35)], fill='#333333', width=3)
    
    # Draw data rows
    for idx, row in enumerate(template['data']):
        y = start_y + (idx + 1) * row_height
        
        # Draw row data
        draw.text((col1_x, y), row[0], fill='black', font=data_font)
        draw.text((col2_x, y), row[1], fill='black', font=data_font)
        
        # Draw light separator line
        draw.line([(40, y + 35), (860, y + 35)], fill='#dddddd', width=1)
    
    # Save image
    filename = os.path.join(output_dir, f'hazop_{template_type}_template.png')
    img.save(filename)
    
    print(f"✓ Generated: {filename}")
    return filename


def generate_all_templates():
    """Generate all Excel and Image templates"""
    print("=" * 60)
    print("HAZOP Template Generator")
    print("=" * 60)
    print()
    
    print("Generating Excel templates...")
    print("-" * 60)
    for template_type in TEMPLATES.keys():
        generate_excel_template(template_type)
    
    print()
    print("Generating Image templates...")
    print("-" * 60)
    for template_type in TEMPLATES.keys():
        generate_image_template(template_type)
    
    print()
    print("=" * 60)
    print("✓ All templates generated successfully!")
    print("✓ Files saved in 'templates/' directory")
    print("=" * 60)


if __name__ == '__main__':
    generate_all_templates()