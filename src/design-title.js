// Keep acronyms and product names intact after the first letter.
export function designTitle(value) {
    return String(value).trim().replace(/\p{L}/u, letter => letter.toUpperCase()).slice(0, 80).trimEnd();
}
