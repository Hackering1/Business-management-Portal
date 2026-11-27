BizSuite PDF enhancement patch
Back up source and database. Extract the seven source files into the existing BizSuite root, preserving directories. Do not replace .env, media, or database.
Activate .venv, run python manage.py check, python manage.py migrate, python manage.py test documents.test_commercial_quotation documents.test_pdf_template -v 2. Then runserver.
Upload HD Logo.png in company profile, icon.jpg in quotation watermark, and Digital Stamp.png in quotation seal if authorized. Fill verified company and bank details.
One additive migration. Eight renderer/helper tests passed with Django test/timezone substitutes; full Django and database testing not performed. Sample PDFs use fictitious company and bank details. Shared bank configuration retained.
