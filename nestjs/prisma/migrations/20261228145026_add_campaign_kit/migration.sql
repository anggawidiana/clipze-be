-- CreateEnum
CREATE TYPE "CampaignCaptionMode" AS ENUM ('ai', 'template');

-- CreateEnum
CREATE TYPE "CampaignCtaTiming" AS ENUM ('end', 'full');

-- AlterTable
ALTER TABLE "jobs" ADD COLUMN     "campaignId" VARCHAR(12),
ADD COLUMN     "campaignSnapshot" JSONB;

-- CreateTable
CREATE TABLE "campaigns" (
    "id" VARCHAR(12) NOT NULL,
    "name" VARCHAR(80) NOT NULL,
    "brief" TEXT NOT NULL,
    "minDurationSeconds" INTEGER NOT NULL,
    "maxDurationSeconds" INTEGER NOT NULL,
    "requiredHashtags" TEXT[] DEFAULT ARRAY[]::TEXT[],
    "captionMode" "CampaignCaptionMode" NOT NULL DEFAULT 'ai',
    "captionTemplate" TEXT,
    "ctaText" VARCHAR(160),
    "ctaTiming" "CampaignCtaTiming" NOT NULL DEFAULT 'end',
    "logoFile" VARCHAR(255),
    "posterFile" VARCHAR(255),
    "hookMaxPercent" INTEGER,
    "postingChecklist" TEXT[] DEFAULT ARRAY[]::TEXT[],
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "campaigns_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE INDEX "jobs_campaignId_idx" ON "jobs"("campaignId");

-- AddForeignKey
ALTER TABLE "jobs" ADD CONSTRAINT "jobs_campaignId_fkey" FOREIGN KEY ("campaignId") REFERENCES "campaigns"("id") ON DELETE SET NULL ON UPDATE CASCADE;
