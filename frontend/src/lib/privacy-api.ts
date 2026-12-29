export async function privacyFetch(path:string,init?:RequestInit) {
 const token=localStorage.getItem('access_token');
 const response=await fetch(`/api/v1/privacy/${path}`,{...init,headers:{Authorization:`Bearer ${token}`,'Content-Type':'application/json',...init?.headers},cache:'no-store'});
 if (!response.ok) {let detail='La demande n’a pas pu être traitée.';try{const data=await response.json();if(typeof data.detail==='string')detail=data.detail;}catch{}throw new Error(detail);}
 return response;
}
export const personalRightsLabels = {
  access: 'Accès',
  rectification: 'Rectification',
  erasure: 'Effacement',
  portability: 'Portabilité',
  objection: 'Opposition',
  restriction: 'Limitation',
};
export const rightsLabels: Record<string, string> = { ...personalRightsLabels, cancellation: 'Résiliation', switching: 'Réversibilité' };
export const requestStatus:Record<string,string>={received:'Reçue',in_progress:'En cours',answered:'Réponse disponible',refused:'Refus motivé'};
export interface RightsRequest {id:number;workspace_id:number|null;kind:string;scope:string;status:string;details:string;created_at:string;response_due_at:string;response:string|null;}

const requestsPerPage = 20;

export async function fetchRightsPage<T extends RightsRequest>(
  path: 'requests' | 'admin/requests',
  page: number,
  signal: AbortSignal,
  status?: string,
  caseNumber?: number,
): Promise<{ items: T[]; hasMore: boolean }> {
  const params = new URLSearchParams({ limit: String(requestsPerPage), offset: String(page * requestsPerPage) });
  if (status) params.set('status', status);
  if (caseNumber !== undefined) params.set('case_number', String(caseNumber));
  const response = await privacyFetch(path + '?' + params, { signal });
  return {
    items: await response.json(),
    hasMore: response.headers.get('X-Radar-Has-More') === 'true',
  };
}
