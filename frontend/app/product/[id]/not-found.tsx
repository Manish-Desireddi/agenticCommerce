import { NotFoundCard } from '@/components/states/NotFoundCard';

export default function ProductNotFound() {
  return (
    <NotFoundCard
      title="Product not found"
      message="This product isn't in the catalog, or it was removed. Search the catalog for something similar."
    />
  );
}
