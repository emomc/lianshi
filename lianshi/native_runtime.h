#ifndef LIANSHI_NATIVE_RUNTIME_H
#define LIANSHI_NATIVE_RUNTIME_H

#include <inttypes.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

typedef struct {
    int line;
    int column;
} LiPos;

typedef struct {
    const char *data;
    size_t size;
} LiText;

typedef enum {
    LI_NIL,
    LI_INT,
    LI_BOOL,
    LI_TEXT,
} LiKind;

typedef struct {
    LiKind kind;
    union {
        int64_t integer;
        bool boolean;
        LiText text;
    } as;
} LiValue;

static inline LiValue li_nil(void) {
    return (LiValue){.kind = LI_NIL};
}

static inline LiValue li_int(int64_t value) {
    return (LiValue){.kind = LI_INT, .as.integer = value};
}

static inline LiValue li_bool(bool value) {
    return (LiValue){.kind = LI_BOOL, .as.boolean = value};
}

static inline LiValue li_text(const char *data, size_t size) {
    return (LiValue){.kind = LI_TEXT, .as.text = {data, size}};
}

static _Noreturn void li_fail(LiPos pos, const char *message) {
    fprintf(stderr, "%d:%d: %s\n", pos.line, pos.column, message);
    exit(EXIT_FAILURE);
}

static inline bool li_truth(LiValue value, LiPos pos) {
    if (value.kind != LI_BOOL) {
        li_fail(pos, "expected a Boolean (true or false)");
    }
    return value.as.boolean;
}

static inline int64_t li_number(LiValue value, LiPos pos) {
    if (value.kind != LI_INT) {
        li_fail(pos, "expected an integer");
    }
    return value.as.integer;
}

static inline LiValue li_unary(const char *op, LiValue value, LiPos pos) {
    if (strcmp(op, "!") == 0) {
        return li_bool(!li_truth(value, pos));
    }
    if (strcmp(op, "-") == 0) {
        if (value.kind != LI_INT) {
            li_fail(pos, "unary '-' expects an integer");
        }
        if (value.as.integer == INT64_MIN) {
            li_fail(pos, "64-bit integer overflow");
        }
        return li_int(-value.as.integer);
    }
    li_fail(pos, "unsupported unary operator");
}

static inline bool li_equal(LiValue left, LiValue right) {
    if (left.kind != right.kind) {
        return false;
    }
    switch (left.kind) {
        case LI_NIL:
            return true;
        case LI_INT:
            return left.as.integer == right.as.integer;
        case LI_BOOL:
            return left.as.boolean == right.as.boolean;
        case LI_TEXT: {
            size_t size = left.as.text.size;
            return size == right.as.text.size &&
                (size == 0 || memcmp(left.as.text.data, right.as.text.data, size) == 0);
        }
    }
    return false;
}

typedef struct LiAllocation {
    struct LiAllocation *next;
    char bytes[];
} LiAllocation;

static LiAllocation *li_allocations;

static void li_release_allocations(void) {
    while (li_allocations != NULL) {
        LiAllocation *item = li_allocations;
        li_allocations = item->next;
        free(item);
    }
}

static inline LiValue li_concat(LiText left, LiText right, LiPos pos) {
    if (left.size == 0) {
        return li_text(right.data, right.size);
    }
    if (right.size == 0) {
        return li_text(left.data, left.size);
    }
    if (left.size > SIZE_MAX - sizeof(LiAllocation) ||
        right.size > SIZE_MAX - sizeof(LiAllocation) - left.size) {
        li_fail(pos, "string is too large");
    }
    if (li_allocations == NULL && atexit(li_release_allocations) != 0) {
        li_fail(pos, "unable to register string cleanup");
    }

    size_t size = left.size + right.size;
    LiAllocation *item = malloc(sizeof(*item) + size);
    if (item == NULL) {
        li_fail(pos, "out of memory while concatenating strings");
    }
    item->next = li_allocations;
    li_allocations = item;
    memcpy(item->bytes, left.data, left.size);
    memcpy(item->bytes + left.size, right.data, right.size);
    return li_text(item->bytes, size);
}

static inline int64_t li_multiply(int64_t left, int64_t right, LiPos pos) {
    bool negative = (left < 0) != (right < 0);
    // Unsigned magnitudes represent abs(INT64_MIN) without signed overflow.
    uint64_t a = left < 0 ? -(uint64_t)left : (uint64_t)left;
    uint64_t b = right < 0 ? -(uint64_t)right : (uint64_t)right;
    uint64_t limit = (uint64_t)INT64_MAX + negative;
    if (b != 0 && a > limit / b) {
        li_fail(pos, "64-bit integer overflow");
    }
    uint64_t product = a * b;
    if (product > (uint64_t)INT64_MAX) {
        return INT64_MIN;
    }
    return negative ? -(int64_t)product : (int64_t)product;
}

static inline LiValue li_binary(const char *op, LiValue left, LiValue right, LiPos pos) {
    if (strcmp(op, "==") == 0) {
        return li_bool(li_equal(left, right));
    }
    if (strcmp(op, "!=") == 0) {
        return li_bool(!li_equal(left, right));
    }
    if (strcmp(op, "+") == 0 && left.kind == LI_TEXT && right.kind == LI_TEXT) {
        return li_concat(left.as.text, right.as.text, pos);
    }
    if (left.kind != LI_INT || right.kind != LI_INT) {
        char message[80];
        snprintf(message, sizeof(message), "operator '%s' expects two integers", op);
        li_fail(pos, message);
    }

    int64_t a = left.as.integer;
    int64_t b = right.as.integer;
    switch (op[0]) {
        case '+':
            if ((b > 0 && a > INT64_MAX - b) || (b < 0 && a < INT64_MIN - b)) {
                li_fail(pos, "64-bit integer overflow");
            }
            return li_int(a + b);
        case '-':
            if ((b > 0 && a < INT64_MIN + b) || (b < 0 && a > INT64_MAX + b)) {
                li_fail(pos, "64-bit integer overflow");
            }
            return li_int(a - b);
        case '*':
            return li_int(li_multiply(a, b, pos));
        case '/':
        case '%':
            if (b == 0) {
                li_fail(pos, "division by zero");
            }
            if (a == INT64_MIN && b == -1) {
                if (op[0] == '%') {
                    return li_int(0);
                }
                li_fail(pos, "64-bit integer overflow");
            }
            return li_int(op[0] == '/' ? a / b : a % b);
        case '<':
            return li_bool(op[1] == '=' ? a <= b : a < b);
        case '>':
            return li_bool(op[1] == '=' ? a >= b : a > b);
        default:
            li_fail(pos, "unsupported binary operator");
    }
}

static inline LiValue li_len(LiValue value, LiPos pos) {
    if (value.kind != LI_TEXT) {
        li_fail(pos, "'len' expects a string");
    }
    size_t size = value.as.text.size;
    uint64_t count = 0;
    for (size_t i = 0; i < size; i++) {
        unsigned char byte = (unsigned char)value.as.text.data[i];
        // Emitted UTF-8 is well-formed. Each non-continuation byte starts a code point.
        if ((byte & 0xC0) != 0x80) {
            count++;
        }
    }
    if (count > (uint64_t)INT64_MAX) {
        li_fail(pos, "string length exceeds the 64-bit integer range");
    }
    return li_int((int64_t)count);
}

static inline void li_print(LiValue value, LiPos pos) {
#ifdef _WIN32
    static bool binary_output;
    if (!binary_output) {
        if (_setmode(_fileno(stdout), _O_BINARY) == -1) {
            li_fail(pos, "unable to prepare standard output");
        }
        binary_output = true;
    }
#endif

    bool failed = false;
    switch (value.kind) {
        case LI_NIL:
            failed = fputs("nil", stdout) == EOF;
            break;
        case LI_INT:
            failed = fprintf(stdout, "%" PRId64, value.as.integer) < 0;
            break;
        case LI_BOOL:
            failed = fputs(value.as.boolean ? "true" : "false", stdout) == EOF;
            break;
        case LI_TEXT: {
            size_t size = value.as.text.size;
            failed = size != 0 && fwrite(value.as.text.data, 1, size, stdout) != size;
            break;
        }
    }
    if (failed || fputc('\n', stdout) == EOF || fflush(stdout) == EOF) {
        li_fail(pos, "unable to write to standard output");
    }
}

#endif
