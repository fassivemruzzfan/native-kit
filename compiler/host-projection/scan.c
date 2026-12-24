/* Output the top-level declaration table for exactly one complete Blood source.
 * No file writes, networking or Blood evaluation; any uncertain input is kept. */
#include <tree_sitter/api.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
extern const TSLanguage *tree_sitter_blood(void);
static int equal(TSNode n, const char *k) { return !ts_node_is_null(n) && !strcmp(ts_node_type(n), k); }
int main(void) {
  const size_t limit = 16u * 1024u * 1024u;
  size_t size = 0, cap = 16384; int rc = 1;
  char *src = malloc(cap); if (!src) return 2;
  while (!feof(stdin)) {
    if (size == cap) {
      if (cap >= limit) { free(src); return 1; }   /* conservative refusal */
      char *more = realloc(src, cap *= 2); if (!more) { free(src); return 2; } src = more;
    }
    size += fread(src + size, 1, cap - size, stdin);
    if (ferror(stdin)) { free(src); return 2; }
  }
  TSParser *p = ts_parser_new(); if (!p || !ts_parser_set_language(p, tree_sitter_blood())) { free(src); return 2; }
  TSTree *t = ts_parser_parse_string(p, NULL, src, (uint32_t)size);
  if (!t) { ts_parser_delete(p); free(src); return 2; }
  TSNode root = ts_tree_root_node(t); uint32_t n = ts_node_named_child_count(root);
  if (ts_node_has_error(root) || !equal(root,"source_file") || ts_node_end_byte(root)!=size) goto done;
  for (uint32_t i = 0; i < n; i++) {
    TSNode node = ts_node_named_child(root, i); const char *kind = ts_node_type(node);
    uint32_t a = ts_node_start_byte(node), b = ts_node_end_byte(node);
    if (a > b || b > size) goto done;
    if (equal(node,"test_item")) {
      TSNode name = ts_node_child_by_field_name(node,"name",4), body=ts_node_child_by_field_name(node,"body",4);
      if (!equal(name,"string") || !equal(body,"block")) goto done;
      uint32_t s=ts_node_start_byte(body), e=ts_node_end_byte(body);
      if (s < a || s >= e || e != b || src[s]!='{' || src[e-1]!='}') goto done;
    }
    if (printf("%s\t%u\t%u\n",kind,a,b)<0) { rc=2; goto done; }
  }
  rc=0;
done:
  ts_tree_delete(t); ts_parser_delete(p); free(src);
  return rc;
}
