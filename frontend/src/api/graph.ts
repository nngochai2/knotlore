/** Graph API (#12; spec §8): reads for the canvas, and human corrections. */
import { api, unwrap } from "@/api/http";
import type { RelationshipType } from "@/lib/graph-view";

const byId = (id: string) => ({ params: { path: { relationship_id: id } } });

export function searchNodes(q: string) {
  return unwrap(api.GET("/api/graph/search", { params: { query: { q } } }));
}

export function getSubgraph(centerId: string) {
  return unwrap(api.GET("/api/graph/subgraph", { params: { query: { center_id: centerId } } }));
}

/** What each of these documents has in the graph (#211). */
export function getDocumentNodes(docIds: string[]) {
  return unwrap(api.GET("/api/graph/documents", { params: { query: { doc_id: docIds } } }));
}

/** One document's nodes and the edges among them. */
export function getDocumentGraph(docId: string) {
  return unwrap(api.GET("/api/graph/document", { params: { query: { doc_id: docId } } }));
}

/** The most-connected nodes, capped by the server (#142). */
export function getOverview(limit?: number) {
  return unwrap(api.GET("/api/graph/overview", { params: { query: { limit } } }));
}

export function createRelationship(fromId: string, toId: string, type: RelationshipType) {
  return unwrap(api.POST("/api/graph/relationships", { body: { from_id: fromId, to_id: toId, type } }));
}

/** The edge that comes back has a new id when its type changed. */
export function retypeRelationship(id: string, type: RelationshipType) {
  return unwrap(api.PUT("/api/graph/relationships/{relationship_id}", { ...byId(id), body: { type } }));
}

export function deleteRelationship(id: string) {
  return unwrap(api.DELETE("/api/graph/relationships/{relationship_id}", byId(id)));
}
