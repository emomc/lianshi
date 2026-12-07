#ifndef LIANSHI_NATIVE_WINDOW_H
#define LIANSHI_NATIVE_WINDOW_H

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <math.h>
#include <stdint.h>
#include <stdlib.h>

typedef struct {
    int64_t x;
    int64_t y;
    int64_t radius;
} LiNativeCircle;

static struct {
    int64_t width;
    int64_t height;
    LiPos position;
    LiNativeCircle *circles;
    size_t count;
    size_t capacity;
    int margin;
    int border;
} li_scene;

static void li_canvas(LiValue width, LiValue height, LiPos position) {
    if (li_scene.width) {
        li_fail(position, "A canvas has already been defined.");
    }
    int64_t logical_width = li_number(width, position);
    int64_t logical_height = li_number(height, position);
    if (logical_width <= 0 || logical_height <= 0) {
        li_fail(position, "Canvas width and height must be positive integers.");
    }
    li_scene.width = logical_width;
    li_scene.height = logical_height;
    li_scene.position = position;
}

static void li_circle(LiValue x, LiValue y, LiValue radius, LiPos position) {
    if (!li_scene.width) {
        li_fail(position, "Define a canvas before drawing a circle.");
    }
    LiNativeCircle circle = {
        li_number(x, position), li_number(y, position), li_number(radius, position),
    };
    if (circle.radius <= 0) {
        li_fail(position, "Circle radius must be positive.");
    }
    if (li_scene.count == li_scene.capacity) {
        if (li_scene.capacity > SIZE_MAX / 2 / sizeof(*li_scene.circles)) {
            li_fail(position, "Too many circles to store.");
        }
        size_t capacity = li_scene.capacity ? li_scene.capacity * 2 : 8;
        LiNativeCircle *circles = realloc(li_scene.circles, capacity * sizeof(*circles));
        if (!circles) {
            li_fail(position, "Unable to allocate memory for the circle.");
        }
        li_scene.circles = circles;
        li_scene.capacity = capacity;
    }
    li_scene.circles[li_scene.count++] = circle;
}

static long double li_canvas_fit(int available_width, int available_height) {
    long double x = (long double)available_width / li_scene.width;
    long double y = (long double)available_height / li_scene.height;
    return x < y ? x : y;
}

static int li_canvas_extent(int64_t logical_size, long double scale) {
    int extent = (int)roundl(logical_size * scale);
    return extent > 0 ? extent : 1;
}

static int li_clip_pixel(long double pixel, int low, int high) {
    if (pixel <= low) {
        return low;
    }
    if (pixel >= high) {
        return high;
    }
    return (int)pixel;
}

static BOOL li_draw_native_circle(HDC dc, RECT paper, long double scale, LiNativeCircle circle) {
    long double x = paper.left + circle.x * scale;
    long double y = paper.top + circle.y * scale;
    long double radius = circle.radius * scale;
    if (x + radius < paper.left || x - radius >= paper.right) {
        return TRUE;
    }

    // Clip spans in floating point before converting to GDI pixel coordinates.
    // This keeps even very large logical coordinates within the drawable area.
    int top = li_clip_pixel(ceill(y - radius - 0.5L), paper.top, paper.bottom);
    int bottom = li_clip_pixel(floorl(y + radius - 0.5L) + 1, paper.top, paper.bottom);
    for (int row = top; row < bottom; row++) {
        long double distance = fabsl(row + 0.5L - y);
        if (distance >= radius) {
            continue;
        }
        long double half_span = sqrtl((radius - distance) * (radius + distance));
        int left = li_clip_pixel(ceill(x - half_span - 0.5L), paper.left, paper.right);
        int right = li_clip_pixel(floorl(x + half_span - 0.5L) + 1, paper.left, paper.right);
        if (right > left && !PatBlt(dc, left, row, right - left, 1, PATCOPY)) {
            return FALSE;
        }
    }
    return TRUE;
}

static BOOL li_fill_native_rect(HDC dc, RECT area, COLORREF color) {
    return SetDCBrushColor(dc, color) != CLR_INVALID
        && PatBlt(dc, area.left, area.top, area.right - area.left, area.bottom - area.top, PATCOPY);
}

static BOOL li_render_canvas(HDC dc, RECT client) {
    HGDIOBJ previous_brush = SelectObject(dc, GetStockObject(DC_BRUSH));
    if (!previous_brush || previous_brush == HGDI_ERROR) {
        return FALSE;
    }
    BOOL painted = li_fill_native_rect(dc, client, RGB(0x15, 0x1d, 0x28));
    int inset = 2 * (li_scene.margin + li_scene.border);
    int available_width = client.right - inset;
    int available_height = client.bottom - inset;
    if (painted && available_width > 0 && available_height > 0) {
        long double scale = li_canvas_fit(available_width, available_height);
        int width = li_canvas_extent(li_scene.width, scale);
        int height = li_canvas_extent(li_scene.height, scale);
        int left = (client.right - width) / 2;
        int top = (client.bottom - height) / 2;
        RECT paper = {left, top, left + width, top + height};
        int border = li_scene.border;
        RECT edge = {paper.left - border, paper.top - border,
                     paper.right + border, paper.bottom + border};
        painted = li_fill_native_rect(dc, edge, RGB(0x46, 0x54, 0x67))
            && li_fill_native_rect(dc, paper, RGB(0xf3, 0xf6, 0xfa))
            && SetDCBrushColor(dc, RGB(0x31, 0x58, 0xae)) != CLR_INVALID;
        for (size_t index = 0; painted && index < li_scene.count; index++) {
            painted = li_draw_native_circle(dc, paper, scale, li_scene.circles[index]);
        }
    }
    SelectObject(dc, previous_brush);
    return painted;
}

static BOOL li_paint_canvas(HDC dc, RECT client) {
    if (client.right == 0 || client.bottom == 0) {
        return TRUE;
    }
    HDC buffer = CreateCompatibleDC(dc);
    if (!buffer) {
        return li_render_canvas(dc, client);
    }
    HBITMAP bitmap = CreateCompatibleBitmap(dc, client.right, client.bottom);
    HGDIOBJ previous_bitmap = bitmap ? SelectObject(buffer, bitmap) : NULL;
    BOOL painted;
    if (previous_bitmap && previous_bitmap != HGDI_ERROR) {
        painted = li_render_canvas(buffer, client)
            && BitBlt(dc, 0, 0, client.right, client.bottom, buffer, 0, 0, SRCCOPY);
        SelectObject(buffer, previous_bitmap);
    } else {
        painted = li_render_canvas(dc, client);
    }
    if (bitmap) {
        DeleteObject(bitmap);
    }
    DeleteDC(buffer);
    return painted;
}

static LRESULT CALLBACK li_canvas_proc(HWND window, UINT message, WPARAM wparam, LPARAM lparam) {
    switch (message) {
    case WM_ERASEBKGND:
        return 1;
    case WM_PAINT: {
        PAINTSTRUCT paint;
        RECT client;
        HDC dc = BeginPaint(window, &paint);
        BOOL painted = dc && GetClientRect(window, &client) && li_paint_canvas(dc, client);
        if (dc) {
            EndPaint(window, &paint);
        }
        if (!painted) {
            li_fail(li_scene.position, "Unable to paint the native drawing window.");
        }
        return 0;
    }
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    default:
        return DefWindowProcW(window, message, wparam, lparam);
    }
}

static int li_system_dpi(void) {
    HDC screen = GetDC(NULL);
    if (!screen) {
        return 96;
    }
    int dpi = GetDeviceCaps(screen, LOGPIXELSX);
    ReleaseDC(NULL, screen);
    return dpi > 0 ? dpi : 96;
}

static RECT li_initial_canvas_window(DWORD style, int dpi) {
    RECT work;
    RECT frame = {0};
    if (!SystemParametersInfoW(SPI_GETWORKAREA, 0, &work, 0)
        || !AdjustWindowRectEx(&frame, style, FALSE, 0)) {
        li_fail(li_scene.position, "Unable to determine the native drawing window size.");
    }
    int work_width = work.right - work.left;
    int work_height = work.bottom - work.top;
    int frame_width = frame.right - frame.left;
    int frame_height = frame.bottom - frame.top;
    int inset = 2 * (li_scene.margin + li_scene.border);
    int available_width = MulDiv(work_width, 4, 5) - frame_width - inset;
    int available_height = MulDiv(work_height, 4, 5) - frame_height - inset;
    long double scale = li_canvas_fit(available_width > 0 ? available_width : 1,
                                      available_height > 0 ? available_height : 1);
    if (scale > 1) {
        scale = 1;
    }
    int width = li_canvas_extent(li_scene.width, scale) + inset;
    int height = li_canvas_extent(li_scene.height, scale) + inset;
    int minimum_width = MulDiv(160, dpi, 96);
    int minimum_height = MulDiv(120, dpi, 96);
    width = (width < minimum_width ? minimum_width : width) + frame_width;
    height = (height < minimum_height ? minimum_height : height) + frame_height;
    int x = work.left + (work_width - width) / 2;
    int y = work.top + (work_height - height) / 2;
    RECT result = {x, y, x + width, y + height};
    return result;
}

static void li_show(void) {
    if (!li_scene.width) {
        return;
    }

    SetProcessDPIAware();
    int dpi = li_system_dpi();
    li_scene.margin = MulDiv(24, dpi, 96);
    li_scene.border = MulDiv(1, dpi, 96);
    if (li_scene.border < 1) {
        li_scene.border = 1;
    }

    DWORD style = WS_OVERLAPPEDWINDOW;
    RECT bounds = li_initial_canvas_window(style, dpi);
    HINSTANCE instance = GetModuleHandleW(NULL);
    const wchar_t class_name[] = L"LianshiNativeCanvas";
    WNDCLASSW window_class = {0};
    window_class.style = CS_HREDRAW | CS_VREDRAW;
    window_class.lpfnWndProc = li_canvas_proc;
    window_class.hInstance = instance;
    window_class.hCursor = LoadCursorW(NULL, MAKEINTRESOURCEW(32512));
    window_class.lpszClassName = class_name;
    if (!RegisterClassW(&window_class)) {
        li_fail(li_scene.position, "Unable to register the native drawing window.");
    }

    HWND window = CreateWindowExW(0, class_name, L"\u8054\u5f0f\u539f\u751f\u753b\u5e03", style,
                                  bounds.left, bounds.top, bounds.right - bounds.left,
                                  bounds.bottom - bounds.top, NULL, NULL, instance, NULL);
    if (!window) {
        UnregisterClassW(class_name, instance);
        li_fail(li_scene.position, "Unable to open the native drawing window. Run it from a Windows desktop session.");
    }
    ShowWindow(window, SW_SHOWNORMAL);
    UpdateWindow(window);

    MSG message;
    BOOL received;
    while ((received = GetMessageW(&message, NULL, 0, 0)) > 0) {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    UnregisterClassW(class_name, instance);
    free(li_scene.circles);
    if (received < 0) {
        li_fail(li_scene.position, "Unable to read native drawing window events.");
    }
}

#endif
