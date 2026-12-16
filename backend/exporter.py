import io
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from backend.database import get_db


def generate_excel_report(category_id: int | None = None, search: str = "") -> bytes:
    """Generates a multi-sheet styled .xlsx report for Shopee Products, Category Breakdown, and KOL Promotions."""
    wb = Workbook()

    header_fill = PatternFill(start_color="EE4D2D", end_color="EE4D2D", fill_type="solid")
    sub_fill = PatternFill(start_color="FFF5F2", end_color="FFF5F2", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=10, bold=True)
    link_font = Font(name="Calibri", size=10, color="0563C1", underline="single")
    thin_border = Border(
        left=Side(style="thin", color="E5E7EB"),
        right=Side(style="thin", color="E5E7EB"),
        top=Side(style="thin", color="E5E7EB"),
        bottom=Side(style="thin", color="E5E7EB"),
    )

    # Sheet 1: Products Ranking
    ws1 = wb.active
    ws1.title = "Thong_Ke_San_Pham"

    headers_1 = [
        "Hạng",
        "Mã SP (Item ID)",
        "Tên Sản Phẩm",
        "Ngành Hàng",
        "Shop",
        "Shopee Mall",
        "Giá Bán (VNĐ)",
        "Hoa Hồng (%)",
        "Lượt Bán 30 Ngày",
        "Doanh Thu 30 Ngày (VNĐ)",
        "Tăng Trưởng 7 Ngày (%)",
        "Tổng Lũy Kế Đã Bán",
        "Số KOL Quảng Bá",
        "Link Sản Phẩm Shopee",
    ]
    ws1.append(headers_1)
    for col_idx in range(1, len(headers_1) + 1):
        cell = ws1.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    query = """
        SELECT p.*, c.name AS category_name, s.name AS shop_name, s.is_mall,
               (SELECT COUNT(DISTINCT kp.kol_id) FROM kol_promotions kp WHERE kp.item_id = p.item_id) AS kol_count
        FROM products p
        JOIN categories c ON c.id = p.category_id
        JOIN shops s ON s.shop_id = p.shop_id
        WHERE 1=1
    """
    params = []
    if category_id:
        query += " AND p.category_id = ?"
        params.append(category_id)
    if search:
        query += " AND (LOWER(p.name) LIKE ? OR LOWER(p.tags) LIKE ? OR LOWER(s.name) LIKE ?)"
        kw = f"%{search.lower()}%"
        params.extend([kw, kw, kw])
    query += " ORDER BY p.revenue_30d DESC"

    with get_db() as conn:
        products = conn.execute(query, params).fetchall()
        kol_promos = conn.execute(
            """
            SELECT kp.*, k.name AS kol_name, k.handle, k.followers, p.name AS product_name, c.name AS category_name
            FROM kol_promotions kp
            JOIN kols k ON k.id = kp.kol_id
            JOIN products p ON p.item_id = kp.item_id
            JOIN categories c ON c.id = p.category_id
            ORDER BY kp.views DESC
            """
        ).fetchall()
        cat_stats = conn.execute(
            """
            SELECT c.name,
                   COUNT(p.item_id) AS product_count,
                   COALESCE(SUM(p.sold_30d), 0) AS total_sold_30d,
                   COALESCE(SUM(p.revenue_30d), 0) AS total_rev_30d,
                   (SELECT COUNT(DISTINCT kp.kol_id)
                    FROM kol_promotions kp
                    JOIN products p2 ON p2.item_id = kp.item_id
                    WHERE p2.category_id = c.id) AS active_kols
            FROM categories c
            LEFT JOIN products p ON p.category_id = c.id
            GROUP BY c.id
            ORDER BY total_rev_30d DESC
            """
        ).fetchall()

    for idx, p in enumerate(products, start=1):
        row_num = idx + 1
        ws1.append(
            [
                idx,
                p["item_id"],
                p["name"],
                p["category_name"],
                p["shop_name"],
                "Mall" if p["is_mall"] else "Thường",
                p["price"],
                p["commission_rate"],
                p["sold_30d"],
                p["revenue_30d"],
                p["growth_rate_7d"],
                p["historical_sold"],
                p["kol_count"],
                p["product_url"],
            ]
        )
        for col_idx in range(1, len(headers_1) + 1):
            c = ws1.cell(row=row_num, column=col_idx)
            c.border = thin_border
            if idx % 2 == 0:
                c.fill = sub_fill

        ws1.cell(row=row_num, column=7).number_format = "#,##0"
        ws1.cell(row=row_num, column=9).number_format = "#,##0"
        ws1.cell(row=row_num, column=10).number_format = "#,##0"
        ws1.cell(row=row_num, column=12).number_format = "#,##0"
        link_cell = ws1.cell(row=row_num, column=14)
        link_cell.hyperlink = p["product_url"]
        link_cell.font = link_font

    widths_1 = [7, 14, 52, 24, 26, 12, 16, 13, 18, 22, 18, 18, 16, 38]
    for i, w in enumerate(widths_1, start=1):
        ws1.column_dimensions[ws1.cell(row=1, column=i).column_letter].width = w

    # Sheet 2: KOL Promotions
    ws2 = wb.create_sheet(title="KOL_Quang_Ba")
    headers_2 = [
        "Tên KOL / KOC",
        "Handle",
        "Nền Tảng",
        "Followers",
        "Ngành Hàng",
        "Sản Phẩm Quảng Bá",
        "Tiêu Đề Nội Dung / Video",
        "Lượt Xem",
        "Click Ước Tính",
        "Ngày Đăng",
        "Link Nội Dung",
    ]
    ws2.append(headers_2)
    for col_idx in range(1, len(headers_2) + 1):
        c = ws2.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font

    for idx, kp in enumerate(kol_promos, start=2):
        ws2.append(
            [
                kp["kol_name"],
                kp["handle"],
                kp["platform"],
                kp["followers"],
                kp["category_name"],
                kp["product_name"],
                kp["content_title"],
                kp["views"],
                kp["estimated_clicks"],
                kp["published_at"],
                kp["content_url"],
            ]
        )
        ws2.cell(row=idx, column=4).number_format = "#,##0"
        ws2.cell(row=idx, column=8).number_format = "#,##0"
        ws2.cell(row=idx, column=9).number_format = "#,##0"
        lc = ws2.cell(row=idx, column=11)
        lc.hyperlink = kp["content_url"]
        lc.font = link_font

    widths_2 = [22, 18, 12, 14, 24, 44, 46, 14, 15, 13, 36]
    for i, w in enumerate(widths_2, start=1):
        ws2.column_dimensions[ws2.cell(row=1, column=i).column_letter].width = w

    # Sheet 3: Category Summary
    ws3 = wb.create_sheet(title="Tong_Quan_Nganh_Hang")
    headers_3 = ["Ngành Hàng", "Số Sản Phẩm Theo Dõi", "Sản Lượng 30 Ngày", "Doanh Thu 30 Ngày (VNĐ)", "Số KOL Tham Gia"]
    ws3.append(headers_3)
    for col_idx in range(1, len(headers_3) + 1):
        c = ws3.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font

    for idx, cs in enumerate(cat_stats, start=2):
        ws3.append([cs["name"], cs["product_count"], cs["total_sold_30d"], cs["total_rev_30d"], cs["active_kols"]])
        ws3.cell(row=idx, column=1).font = bold_font
        ws3.cell(row=idx, column=3).number_format = "#,##0"
        ws3.cell(row=idx, column=4).number_format = "#,##0"

    for i, w in enumerate([28, 22, 20, 26, 18], start=1):
        ws3.column_dimensions[ws3.cell(row=1, column=i).column_letter].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
