import { Button } from '@/components/ui/button';

export function RightsPagination({ page, hasMore, disabled, onPageChange }: {
  page: number;
  hasMore: boolean;
  disabled: boolean;
  onPageChange: (page: number) => void;
}) {
  if (page === 0 && !hasMore) return null;

  return <nav aria-label="Pagination des demandes" className="flex flex-wrap items-center gap-3">
    <Button type="button" variant="outline" disabled={disabled || page === 0} onClick={() => onPageChange(page - 1)}>Page précédente</Button>
    <span role="status" className="text-sm text-muted-foreground">Page {page + 1}</span>
    <Button type="button" variant="outline" disabled={disabled || !hasMore} onClick={() => onPageChange(page + 1)}>Page suivante</Button>
  </nav>;
}
