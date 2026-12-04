import { UniversalPagination } from '#/components/common/universal-pagination'

export interface SkillsPaginationProps {
  currentPage: number
  pageSize: number
  totalItems: number
  onPageChange: (page: number) => void
  onPageSizeChange: (size: number) => void
}

export function SkillsPagination({
  currentPage,
  pageSize,
  totalItems,
  onPageChange,
  onPageSizeChange,
}: SkillsPaginationProps) {
  if (totalItems === 0) return null

  return (
    <UniversalPagination
      page={currentPage}
      pageSize={pageSize}
      total={totalItems}
      onPageChange={onPageChange}
      onPageSizeChange={onPageSizeChange}
      pageSizeOptions={[12, 24, 48, 1000]}
      className="rounded border border-border/60 bg-muted/10 p-2.5 font-mono"
    />
  )
}
