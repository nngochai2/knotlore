/** Instances API (spec §8, ADR-0025/0026). */
import { api, unwrap, type Schemas } from "@/api/http";

export type Instance = Schemas["InstanceOut"];
export type CreateInstanceRequest = Schemas["CreateInstanceRequest"];

const byId = (instanceId: string) => ({ params: { path: { instance_id: instanceId } } });

export function listInstances() {
  return unwrap(api.GET("/api/instances"));
}

export function getInstance(instanceId: string) {
  return unwrap(api.GET("/api/instances/{instance_id}", byId(instanceId)));
}

export function createInstance(payload: CreateInstanceRequest) {
  return unwrap(api.POST("/api/instances", { body: payload }));
}

export function renameInstance(instanceId: string, name: string) {
  return unwrap(api.PATCH("/api/instances/{instance_id}", { ...byId(instanceId), body: { name } }));
}

export function deleteInstance(instanceId: string) {
  return unwrap(api.DELETE("/api/instances/{instance_id}", byId(instanceId)));
}
