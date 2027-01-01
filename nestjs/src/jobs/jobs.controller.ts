import {
  Body,
  Controller,
  Delete,
  Get,
  HttpCode,
  Logger,
  Param,
  Post,
  Query,
  Res,
  StreamableFile,
  UploadedFile,
  UseInterceptors,
} from '@nestjs/common';
import { FileInterceptor } from '@nestjs/platform-express';
import { ZipArchive } from 'archiver';
import type { Response } from 'express';
import { createReadStream } from 'node:fs';
import { extname } from 'node:path';
import { ApiResult } from '../common/api-result.js';
import { SkipResponseWrap } from '../common/decorators/skip-response-wrap.decorator.js';
import { contentDisposition } from '../common/http/content-disposition.js';
import {
  buildCaptionsTxt,
  CAPTIONS_FILE_NAME,
} from './clip-captions.js';
import { CreateJobDto } from './dto/create-job.dto.js';
import { JobListQueryDto } from './dto/job-list-query.dto.js';
import { SourcePreviewDto } from './dto/source-preview.dto.js';
import { THUMBNAIL_CONTENT_TYPES } from './job-file.constants.js';
import { JobFilesService } from './job-files.service.js';
import type { JobDetailResponse, JobSummaryResponse } from './job.mapper.js';
import { jobUploadOptions } from './job-upload.config.js';
import { JobsService } from './jobs.service.js';
import { UploadCleanupInterceptor } from './upload-cleanup.interceptor.js';
import {
  WorkerDispatchService,
  type SourcePreviewResult,
} from './worker-dispatch.service.js';

@Controller('jobs')
export class JobsController {
  private readonly logger = new Logger(JobsController.name);

  constructor(
    private readonly jobs: JobsService,
    private readonly files: JobFilesService,
    private readonly worker: WorkerDispatchService,
  ) {}

  @Post()
  @UseInterceptors(
    UploadCleanupInterceptor,
    FileInterceptor('file', jobUploadOptions),
  )
  create(
    @Body() dto: CreateJobDto,
    @UploadedFile() file?: Express.Multer.File,
  ): Promise<ApiResult<JobDetailResponse>> {
    return this.jobs.create(dto, file);
  }

  @Post('source-preview')
  @HttpCode(200)
  async sourcePreview(
    @Body() dto: SourcePreviewDto,
  ): Promise<ApiResult<SourcePreviewResult>> {
    const preview = await this.worker.fetchSourcePreview(dto.sourceUrl);
    return new ApiResult(preview);
  }

  @Get()
  list(
    @Query() query: JobListQueryDto,
  ): Promise<ApiResult<JobSummaryResponse[]>> {
    return this.jobs.list(query);
  }

  @Get(':id')
  findOne(@Param('id') id: string): Promise<ApiResult<JobDetailResponse>> {
    return this.jobs.findOne(id);
  }

  @Delete(':id')
  @HttpCode(200)
  remove(@Param('id') id: string): Promise<ApiResult<{ id: string }>> {
    return this.jobs.remove(id);
  }

  @Get(':id/download')
  @SkipResponseWrap()
  async downloadAll(
    @Param('id') id: string,
    @Res() response: Response,
  ): Promise<void> {
    const job = await this.jobs.findClipsForDownload(id);
    const entries: Array<{ path: string; name: string }> = [];

    for (const clip of job.clips) {
      const filePath = this.files.resolveJobFile(job.id, clip.fileName);
      await this.files.assertFileExists(
        filePath,
        `File klip ${clip.fileName} tidak ditemukan di penyimpanan.`,
      );
      entries.push({
        path: filePath,
        name: `${String(clip.order).padStart(2, '0')}-${clip.fileName}`,
      });
    }

    response.setHeader('Content-Type', 'application/zip');
    response.setHeader(
      'Content-Disposition',
      contentDisposition(`job-${job.id}-clips.zip`),
    );

    const archive = new ZipArchive({ zlib: { level: 9 } });

    archive.on('error', (error: Error) => {
      this.logger.error(
        `Gagal membuat ZIP untuk Job ${job.id}.`,
        error instanceof Error ? error.stack : String(error),
      );
      response.destroy(error);
    });

    archive.pipe(response);

    for (const entry of entries) {
      archive.file(entry.path, { name: entry.name });
    }

    archive.append(buildCaptionsTxt(job, job.clips), {
      name: CAPTIONS_FILE_NAME,
      store: true,
    });

    await archive.finalize();
  }

  @Get(':id/thumbnail')
  @SkipResponseWrap()
  async thumbnail(
    @Param('id') id: string,
    @Res({ passthrough: true }) response: Response,
  ): Promise<StreamableFile> {
    const job = await this.jobs.findThumbnail(id);
    const filePath = this.files.resolveJobFile(id, job.thumbnailPath);
    const fileSize = await this.files.assertFileExists(
      filePath,
      'Thumbnail tidak ditemukan di penyimpanan.',
    );
    const contentType =
      THUMBNAIL_CONTENT_TYPES[extname(filePath).toLowerCase()] ??
      'application/octet-stream';

    response.setHeader('Content-Type', contentType);
    response.setHeader('Content-Length', fileSize);
    response.setHeader('Cache-Control', 'no-cache');

    return new StreamableFile(createReadStream(filePath));
  }
}
